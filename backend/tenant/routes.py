from __future__ import annotations

import asyncio
from contextlib import suppress
import re
import threading
from datetime import date

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from backend.core.config import ROOT, settings
from backend.brain import service as brain_service
from backend.tenant import access_service, call_service, campaign_service, channel_service, conversation_service, delivery_service, lead_import_service, lead_service, local_voice, outbound_message_service, property_import_service, property_service, service, settings_service, task_service, twilio_voice, viewing_service, voice_test_service
from backend.brain import agent_runtime, realtime_voice

router = APIRouter()
templates = Jinja2Templates(directory=str(ROOT / "backend/templates"))


def tenant_required(request: Request, slug: str):
    tenant = service.get_tenant_by_slug(slug)
    try:
        tenant = service.ensure_workspace_ready(tenant)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    session_slug = request.session.get("tenant_slug")
    user_id = request.session.get("tenant_user_id")
    if session_slug != tenant["slug"] or not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")

    user = service.get_user(tenant, user_id)
    if not user or user["status"] != "ACTIVE":
        request.session.pop("tenant_slug", None)
        request.session.pop("tenant_user_id", None)
        raise HTTPException(status_code=401, detail="Authentication required")

    permission = service.permission_for_request(request.method, request.url.path)
    if permission and not service.user_has_permission(user, permission):
        raise HTTPException(status_code=403, detail=f"Permission required: {permission}")

    return tenant, user


def real_estate_required(tenant):
    if tenant.get("industry_code") != "real_estate":
        raise HTTPException(status_code=404, detail="Real Estate module is not enabled for this workspace.")


def render_workspace(request: Request, slug: str, template: str, extra_context: dict | None = None):
    try:
        tenant, user = tenant_required(request, slug)
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse(url=f"/t/{slug}/login", status_code=302)
        raise
    real_estate_required(tenant)
    context = {"tenant": tenant, "user": user}
    if extra_context:
        context.update(extra_context)
    return templates.TemplateResponse(request=request, name=template, context=context)


@router.get("/t/{slug}/login", response_class=HTMLResponse)
def login_page(slug: str, request: Request):
    tenant = service.get_tenant_by_slug(slug)
    if not tenant:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if request.session.get("tenant_slug") == tenant["slug"] and request.session.get("tenant_user_id"):
        return RedirectResponse(url=f"/t/{tenant['slug']}/", status_code=302)
    from backend.website.domains import is_production_domain_request, marketing_url
    if is_production_domain_request(request):
        target = marketing_url(request, f"/login?workspace={tenant['slug']}")
        return RedirectResponse(url=target, status_code=302)
    workspace_error = None
    try:
        service.ensure_workspace_ready(tenant)
    except ValueError as exc:
        workspace_error = str(exc)
    return templates.TemplateResponse(request=request, name="tenant_login.html", context={"tenant": tenant, "workspace_error": workspace_error})


@router.post("/t/{slug}/api/auth/login")
async def login(slug: str, request: Request):
    tenant = service.get_tenant_by_slug(slug)
    try:
        tenant = service.ensure_workspace_ready(tenant)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    data = await request.json()
    user = service.authenticate_user(tenant, data.get("email") or "", data.get("password") or "")
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    clean_email = (data.get("email") or "").strip().lower()
    available_ws = []
    try:
        from backend.website import auth_service
        auth_service.upsert_directory_entry(
            tenant_id=str(tenant["id"]),
            tenant_user_id=str(user["id"]),
            email=clean_email,
            full_name=user.get("full_name"),
            role_code=str(user.get("role") or "AGENT"),
            status="ACTIVE",
        )
        available_ws = auth_service.get_memberships_for_email(clean_email)
    except Exception:
        pass
    request.session.clear()
    request.session["tenant_slug"] = tenant["slug"]
    request.session["tenant_user_id"] = str(user["id"])
    request.session["user_email"] = clean_email
    if available_ws:
        request.session["available_workspaces"] = [
            {
                "slug": w["slug"],
                "business_name": w["business_name"],
                "role_code": w.get("role_code") or "AGENT",
                "logo_url": w.get("logo_url"),
            }
            for w in available_ws
        ]
    return {"ok": True, "redirect": f"/t/{tenant['slug']}/"}


@router.post("/t/{slug}/api/auth/logout")
def logout(slug: str, request: Request):
    request.session.clear()
    return {"ok": True, "redirect": f"/t/{slug}/login"}


@router.get("/t/{slug}/api/auth/me")
def me(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    return jsonable_encoder({"tenant": tenant, "user": user})


@router.get("/t/{slug}/api/dashboard/stats")
def stats(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    result = service.dashboard_stats(tenant)
    if tenant.get("industry_code") == "real_estate":
        try:
            result["active_leads"] = lead_service.lead_stats(tenant)["total"]
        except Exception:
            result["active_leads"] = 0
        try:
            result["viewings"] = viewing_service.viewing_stats(tenant)["upcoming"]
        except Exception:
            result["viewings"] = 0
        result["phase"] = "2F"
    return result


@router.get("/t/{slug}/", response_class=HTMLResponse)
def dashboard(slug: str, request: Request):
    try:
        tenant, user = tenant_required(request, slug)
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse(url=f"/t/{slug}/login", status_code=302)
        raise
    return templates.TemplateResponse(request=request, name="tenant_dashboard.html", context={"tenant": tenant, "user": user})


# -------------------- Campaigns --------------------
@router.get("/t/{slug}/campaigns", response_class=HTMLResponse)
def campaigns_page(slug: str, request: Request):
    return render_campaigns(request, slug)


def render_campaigns(request: Request, slug: str):
    try:
        tenant, user = tenant_required(request, slug)
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse(url=f"/t/{slug}/login", status_code=302)
        raise
    return templates.TemplateResponse(request=request, name="tenant_campaigns.html", context={
        "tenant": tenant, "user": user,
        "can_manage_campaigns": service.user_has_permission(user, "campaigns.manage"),
        "can_delete_audiences": str(user.get("role_code") or user.get("role") or "").upper() == "MANAGER"
            and service.user_has_permission(user, "campaigns.manage"),
        "can_submit_campaigns": service.user_has_permission(user, "campaigns.submit"),
        "can_approve_campaigns": str(user.get("role_code") or user.get("role") or "").upper() == "MANAGER"
            and service.user_has_permission(user, "campaigns.approve"),
        "can_view_leads": service.user_has_permission(user, "leads.view"),
        "can_manage_leads": service.user_has_permission(user, "leads.manage"),
        "campaign_users": access_service.list_users(tenant),
    })


@router.get("/t/{slug}/api/campaigns")
def campaigns_list(slug: str, request: Request, q: str | None = None, status: str | None = None, channel: str | None = None):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder({"items": campaign_service.list_campaigns(tenant, q, status, channel),
                             "stats": campaign_service.dashboard(tenant)})


@router.post("/t/{slug}/api/campaigns")
async def campaigns_create(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        data = await request.json()
        audience_ids = data.get("audience_ids") or ([data.get("audience_id")] if data.get("audience_id") else [])
        if not isinstance(audience_ids, (list, tuple)):
            audience_ids = [audience_ids]
        if any(isinstance(audience_id, str) and campaign_service.audience_source(tenant, audience_id) == "LEADS" for audience_id in audience_ids) and not service.user_has_permission(user, "leads.view"):
            raise HTTPException(status_code=403, detail="Permission required: leads.view")
        row = campaign_service.create_campaign(tenant, str(user["id"]), data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return jsonable_encoder({"ok": True, "campaign": row})


@router.get("/t/{slug}/api/campaigns/audiences")
def campaigns_audiences(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder({"items": campaign_service.list_audiences(tenant)})


@router.get("/t/{slug}/api/campaigns/audiences/{audience_id}/contacts")
def campaigns_audience_contacts(slug: str, audience_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        source = campaign_service.audience_source(tenant, audience_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Audience not found.")
    if source == "LEADS":
        _require_lead_audience_access(tenant, user)
    try:
        result = campaign_service.audience_contacts(tenant, audience_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Audience not found.")
    if not result:
        raise HTTPException(status_code=404, detail="Audience not found.")
    return jsonable_encoder(result)


@router.delete("/t/{slug}/api/campaigns/audiences/{audience_id}")
def campaigns_audience_delete(slug: str, audience_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    if str(user.get("role_code") or user.get("role") or "").upper() != "MANAGER" or not service.user_has_permission(user, "campaigns.manage"):
        raise HTTPException(status_code=403, detail="Only Managers with campaign management permission can delete audiences.")
    try:
        result = campaign_service.delete_audience(tenant, audience_id, str(user["id"]))
    except ValueError:
        raise HTTPException(status_code=404, detail="Audience not found.")
    if not result:
        raise HTTPException(status_code=404, detail="Audience not found.")
    return jsonable_encoder({"ok": True, "audience": result})


def _require_lead_audience_access(tenant, user):
    if tenant.get("industry_code") != "real_estate":
        raise HTTPException(status_code=404, detail="Lead-based audiences are available for Real Estate workspaces.")
    if not service.user_has_permission(user, "leads.view"):
        raise HTTPException(status_code=403, detail="Permission required: leads.view")


@router.get("/t/{slug}/api/campaigns/audiences/lead-options")
def campaigns_lead_audience_options(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    _require_lead_audience_access(tenant, user)
    return jsonable_encoder(campaign_service.lead_audience_options(tenant))


@router.post("/t/{slug}/api/campaigns/audiences/preview-leads")
async def campaigns_preview_lead_audience(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    _require_lead_audience_access(tenant, user)
    data = await request.json()
    try:
        return jsonable_encoder(campaign_service.preview_lead_audience(
            tenant, data.get("filters") or {}, data.get("channel") or "", limit=200, offset=0
        ))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/t/{slug}/api/campaigns/audiences/from-leads")
async def campaigns_create_lead_audience(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    _require_lead_audience_access(tenant, user)
    try:
        audience = campaign_service.create_lead_audience(tenant, str(user["id"]), await request.json())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return jsonable_encoder({"ok": True, "audience": audience})


@router.get("/t/{slug}/api/campaigns/outbound")
def campaigns_outbound_list(slug: str, request: Request, campaign_id: str | None = None):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder({"items": outbound_message_service.list_outbound_messages(tenant, campaign_id)})


@router.post("/t/{slug}/api/campaigns/{campaign_id}/outbound/prepare")
def campaigns_outbound_prepare(slug: str, campaign_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        result = outbound_message_service.prepare_campaign_messages(tenant, str(user["id"]), campaign_id)
    except ValueError as exc:
        message = str(exc)
        raise HTTPException(status_code=404 if message == "Campaign not found." else 400, detail=message)
    return jsonable_encoder({"ok": True, "queue": result})


@router.post("/t/{slug}/api/campaigns/outbound/{message_id}/provider-submission")
async def campaigns_outbound_provider_submission(slug: str, message_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    data = await request.json()
    try:
        result = outbound_message_service.register_provider_submission(
            tenant, str(user["id"]), message_id,
            data.get("provider_message_id") or "", data.get("status") or "sent",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return jsonable_encoder({"ok": True, "message": result})


@router.post("/webhooks/twilio/{slug}/campaign-whatsapp/inbound")
async def campaign_whatsapp_inbound(slug: str, request: Request):
    form = await request.form()
    params = {str(key): str(value) for key, value in form.multi_items()}
    public_url = f"{settings.twilio_public_base_url}{request.url.path}"
    if not twilio_voice.validate_signature(public_url, params, request.headers.get("X-Twilio-Signature")):
        raise HTTPException(status_code=403, detail="Invalid provider signature")
    tenant = service.get_tenant_by_slug(slug)
    try:
        tenant = service.ensure_workspace_ready(tenant)
    except ValueError:
        raise HTTPException(status_code=404, detail="Workspace not found")
    try:
        result = outbound_message_service.receive_customer_reply(
            tenant,
            provider="TWILIO",
            provider_message_id=params.get("MessageSid", ""),
            from_address=params.get("From", ""),
            to_address=params.get("To", ""),
            body=params.get("Body", ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result["duplicate"]:
        return Response(content="<Response/>", media_type="application/xml")
    return Response(content="<Response/>", media_type="application/xml")


@router.post("/webhooks/twilio/{slug}/campaign-whatsapp/status")
async def campaign_whatsapp_status(slug: str, request: Request):
    form = await request.form()
    params = {str(key): str(value) for key, value in form.multi_items()}
    public_url = f"{settings.twilio_public_base_url}{request.url.path}"
    if not twilio_voice.validate_signature(public_url, params, request.headers.get("X-Twilio-Signature")):
        raise HTTPException(status_code=403, detail="Invalid provider signature")
    tenant = service.get_tenant_by_slug(slug)
    try:
        tenant = service.ensure_workspace_ready(tenant)
    except ValueError:
        raise HTTPException(status_code=404, detail="Workspace not found")
    updated = outbound_message_service.update_provider_status(
        tenant, params.get("MessageSid", ""), params.get("MessageStatus", ""), params.get("ErrorCode")
    )
    return Response(status_code=204 if updated else 404)


@router.post("/t/{slug}/api/campaigns/audiences/from-excel")
async def campaigns_audience_from_excel(slug: str, request: Request,
                                        name: str = Form(...), file: UploadFile = File(...)):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    try:
        if not (file.filename or "").lower().endswith(".xlsx"):
            raise lead_import_service.LeadImportError("Upload a Leads Excel workbook (.xlsx). Other templates and file types are not supported.")
        content = await file.read(lead_import_service.MAX_UPLOAD_BYTES + 1)
        result = campaign_service.create_audience_from_lead_workbook(
            tenant, str(user["id"]), name, content
        )
        return jsonable_encoder({"ok": True, **result})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        await file.close()


@router.get("/t/{slug}/api/campaigns/{campaign_id}")
def campaigns_get(slug: str, campaign_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    row = campaign_service.get_campaign(tenant, campaign_id)
    if not row:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if row.get("audience_source") == "LEADS" and not service.user_has_permission(user, "leads.view"):
        raise HTTPException(status_code=403, detail="Permission required: leads.view")
    return jsonable_encoder(row)


@router.post("/t/{slug}/api/campaigns/{campaign_id}/{action}")
async def campaigns_transition(slug: str, campaign_id: str, action: str, request: Request):
    tenant, user = tenant_required(request, slug)
    if action.lower() in {"approve", "reject"} and str(user.get("role_code") or user.get("role") or "").upper() != "MANAGER":
        raise HTTPException(status_code=403, detail="Only a Manager can approve or disapprove campaigns.")
    try:
        details = await request.json()
        row = campaign_service.transition(tenant, campaign_id, str(user["id"]), action, details)
    except ValueError as exc:
        message = str(exc)
        raise HTTPException(status_code=404 if message == "Campaign not found." else 400, detail=message)
    return jsonable_encoder({"ok": True, "campaign": row})


@router.get("/t/{slug}", include_in_schema=False)
def dashboard_no_slash(slug: str):
    return RedirectResponse(url=f"/t/{slug}/", status_code=307)


# -------------------- Properties --------------------
@router.get("/t/{slug}/properties", response_class=HTMLResponse)
def properties_page(slug: str, request: Request):
    return render_workspace(request, slug, "tenant_properties.html")


@router.get("/t/{slug}/api/properties")
def properties_list(
    slug: str,
    request: Request,
    q: str | None = None,
    status: str | None = None,
    purpose: str | None = None,
    property_type: str | None = None,
    area: str | None = None,
    created_by: str | None = None,
    uploader: str | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)
    try:
        rows = property_service.list_properties(
            tenant,
            q=q,
            status=status,
            purpose=purpose,
            property_type=property_type,
            area=area,
            created_by=created_by,
            uploader=uploader,
            created_from=created_from,
            created_to=created_to,
        )
        return jsonable_encoder({
            "items": rows,
            "count": len(rows),
            "stats": property_service.property_stats(tenant),
            "uploaders": property_service.list_property_uploaders(tenant),
        })
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unable to load properties: {exc}")


@router.get("/t/{slug}/api/properties/{property_id}")
def property_get(slug: str, property_id: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)
    row = property_service.get_property(tenant, property_id)
    if not row:
        raise HTTPException(status_code=404, detail="Property not found")
    return jsonable_encoder(row)


@router.post("/t/{slug}/api/properties")
async def property_create(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    data = await request.json()
    try:
        row = property_service.create_property(tenant, str(user["id"]), data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Property save failed: {exc}")
    return jsonable_encoder({"ok": True, "property": row})


@router.put("/t/{slug}/api/properties/{property_id}")
async def property_update(slug: str, property_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    data = await request.json()
    try:
        row = property_service.update_property(tenant, str(user["id"]), property_id, data)
    except ValueError as exc:
        message = str(exc)
        raise HTTPException(status_code=404 if message == "Property not found." else 400, detail=message)
    return jsonable_encoder({"ok": True, "property": row})


@router.delete("/t/{slug}/api/properties/{property_id}")
def property_archive(slug: str, property_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    try:
        property_service.archive_property(tenant, str(user["id"]), property_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"ok": True}


# -------------------- Phase 2I: Property Bulk Import --------------------
@router.get("/t/{slug}/properties/import", response_class=HTMLResponse)
def property_import_page(slug: str, request: Request):
    return render_workspace(request, slug, "tenant_property_import.html")


@router.get("/t/{slug}/api/property-import/template")
def property_import_template(
    slug: str,
    request: Request,
    quantity: int = 5,
):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)

    try:
        template_path = (
            property_import_service
            .build_template_package(
                tenant,
                quantity,
            )
        )

    except property_import_service.PropertyImportError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    return FileResponse(
        path=str(template_path),
        media_type="application/zip",
        filename=(
            "AgentOS_Property_Import_Template_"
            f"{int(quantity)}.zip"
        ),
    )


@router.get("/t/{slug}/api/property-import/testing-example")
def property_import_testing_example(
    slug: str,
    request: Request,
):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)

    example_path = (
        ROOT
        / "backend"
        / "resources"
        / "property_import"
        / "AgentOS_3_Row_Property_Test.xlsx"
    )

    if not example_path.exists():
        raise HTTPException(
            status_code=404,
            detail="3-row property testing workbook is missing.",
        )

    return FileResponse(
        path=str(example_path),
        media_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
        filename="AgentOS_3_Row_Property_Test.xlsx",
    )


@router.post("/t/{slug}/api/property-import/validate")
async def property_import_validate(
    slug: str,
    request: Request,
    import_name: str = Form(...),
    duplicate_mode: str = Form("SKIP"),
    file: UploadFile = File(...),
):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)

    try:
        batch = property_import_service.create_batch(
            tenant,
            str(user["id"]),
            import_name=import_name,
            original_filename=file.filename or "upload",
            duplicate_mode=duplicate_mode,
        )

        batch_id = str(batch["id"])
        source_path = property_import_service.source_path_for_batch(tenant, batch_id)
        source_path.parent.mkdir(parents=True, exist_ok=True)

        total = 0
        with source_path.open("wb") as target:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break

                total += len(chunk)
                if total > property_import_service.MAX_UPLOAD_BYTES:
                    raise property_import_service.PropertyImportError(
                        "Import package exceeds the 500 MB upload limit."
                    )

                target.write(chunk)

        result = property_import_service.validate_batch(
            tenant,
            batch_id,
        )

        return jsonable_encoder(result)

    except property_import_service.PropertyImportError as exc:
        try:
            if "batch_id" in locals():
                property_import_service.mark_batch_failed(
                    tenant,
                    batch_id,
                    str(exc),
                )
        except Exception:
            pass
        raise HTTPException(status_code=400, detail=str(exc))

    except Exception as exc:
        try:
            if "batch_id" in locals():
                property_import_service.mark_batch_failed(
                    tenant,
                    batch_id,
                    str(exc),
                )
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Property import validation failed: {exc}")

    finally:
        await file.close()


@router.post("/t/{slug}/api/property-import/{batch_id}/commit")
def property_import_commit(slug: str, batch_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)

    try:
        result = property_import_service.commit_batch(
            tenant,
            str(user["id"]),
            batch_id,
        )
        return jsonable_encoder(result)

    except property_import_service.PropertyImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    except Exception as exc:
        property_import_service.mark_batch_failed(
            tenant,
            batch_id,
            str(exc),
        )
        raise HTTPException(status_code=500, detail=f"Property import failed: {exc}")


@router.get("/t/{slug}/api/property-import/history")
def property_import_history(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)
    return jsonable_encoder({
        "items": property_import_service.list_batches(tenant)
    })


@router.get("/t/{slug}/api/property-import/{batch_id}")
def property_import_details(slug: str, batch_id: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)

    try:
        return jsonable_encoder(
            property_import_service.batch_details(
                tenant,
                batch_id,
            )
        )
    except property_import_service.PropertyImportError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# -------------------- Phase 2C: Leads --------------------
@router.get("/t/{slug}/leads", response_class=HTMLResponse)
def leads_page(slug: str, request: Request):
    return render_workspace(request, slug, "tenant_leads.html")


@router.get("/t/{slug}/leads/import", response_class=HTMLResponse)
def lead_import_page(slug: str, request: Request):
    return render_workspace(request, slug, "tenant_lead_import.html")


@router.get("/t/{slug}/api/leads/import/template")
def lead_import_template(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)
    return Response(
        content=lead_import_service.build_template(),
        media_type=lead_import_service.XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": 'attachment; filename="AgentOS_Lead_Import_Template.xlsx"'},
    )


@router.post("/t/{slug}/api/leads/import/preview")
async def lead_import_preview(slug: str, request: Request, import_name: str = Form(...), file: UploadFile = File(...)):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)
    try:
        if not (file.filename or "").lower().endswith(".xlsx"):
            raise lead_import_service.LeadImportError("Upload an Excel .xlsx workbook. ZIP files are not supported for leads.")
        content = await file.read(lead_import_service.MAX_UPLOAD_BYTES + 1)
        return jsonable_encoder(lead_import_service.preview_leads(tenant, content, import_name))
    except lead_import_service.LeadImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        await file.close()


@router.post("/t/{slug}/api/leads/import/commit")
async def lead_import_commit(slug: str, request: Request, import_name: str = Form(...), file: UploadFile = File(...)):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    try:
        if not (file.filename or "").lower().endswith(".xlsx"):
            raise lead_import_service.LeadImportError("Upload an Excel .xlsx workbook. ZIP files are not supported for leads.")
        content = await file.read(lead_import_service.MAX_UPLOAD_BYTES + 1)
        return jsonable_encoder(lead_import_service.import_leads(tenant, str(user["id"]), content, import_name))
    except lead_import_service.LeadImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        await file.close()


@router.get("/t/{slug}/api/leads")
def leads_list(slug: str, request: Request, q: str | None = None, stage: str | None = None):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)
    stages = lead_service.list_stages(tenant)
    rows = lead_service.list_leads(tenant, q=q, stage=stage)
    return jsonable_encoder({"items": rows, "count": len(rows), "stages": stages,
                             "agents": lead_service.list_agents(tenant),
                             "stats": lead_service.lead_stats(tenant)})


@router.get("/t/{slug}/api/leads/phone-check")
def lead_phone_check(slug: str, request: Request, phone: str, exclude_lead_id: str | None = None):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)
    return {"available": not lead_service.phone_in_use(tenant, phone, exclude_lead_id=exclude_lead_id)}


@router.get("/t/{slug}/api/leads/{lead_id}")
def lead_get(slug: str, lead_id: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)
    row = lead_service.get_lead(tenant, lead_id)
    if not row:
        raise HTTPException(status_code=404, detail="Lead not found")
    return jsonable_encoder(row)


@router.put("/t/{slug}/api/leads/{lead_id}/marketing-consent")
async def lead_marketing_consent_update(slug: str, lead_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    try:
        consent = campaign_service.record_lead_marketing_consent(
            tenant, str(user["id"]), lead_id, await request.json()
        )
    except ValueError as exc:
        message = str(exc)
        raise HTTPException(status_code=404 if message == "Lead not found." else 400, detail=message)
    return jsonable_encoder({"ok": True, "consent": consent})


@router.post("/t/{slug}/api/leads")
async def lead_create(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    try:
        row = lead_service.create_lead(tenant, str(user["id"]), await request.json())
        return jsonable_encoder({"ok": True, "lead": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/t/{slug}/api/leads/{lead_id}")
async def lead_update(slug: str, lead_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    try:
        row = lead_service.update_lead(tenant, str(user["id"]), lead_id, await request.json())
        return jsonable_encoder({"ok": True, "lead": row})
    except ValueError as exc:
        raise HTTPException(status_code=404 if str(exc) == "Lead not found." else 400, detail=str(exc))


@router.patch("/t/{slug}/api/leads/{lead_id}/stage")
async def lead_stage(slug: str, lead_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    data = await request.json()
    try:
        row = lead_service.move_stage(tenant, str(user["id"]), lead_id, data.get("stage_code") or "")
        return jsonable_encoder({"ok": True, "lead": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/t/{slug}/api/leads/{lead_id}")
def lead_archive(slug: str, lead_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    try:
        lead_service.archive_lead(tenant, str(user["id"]), lead_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"ok": True}


# -------------------- Pipeline --------------------
@router.get("/t/{slug}/pipeline", response_class=HTMLResponse)
def pipeline_page(slug: str, request: Request):
    return render_workspace(request, slug, "tenant_pipeline.html")


@router.get("/t/{slug}/pipeline/stage/{stage_code}", response_class=HTMLResponse)
def pipeline_stage_page(slug: str, stage_code: str, request: Request):
    return render_workspace(
        request,
        slug,
        "tenant_pipeline.html",
        {"stage_code": stage_code.upper()},
    )


@router.get("/t/{slug}/api/pipeline")
def pipeline_data(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)
    return jsonable_encoder({"stages": lead_service.pipeline_data(tenant)})


# -------------------- Viewings --------------------
@router.get("/t/{slug}/viewings", response_class=HTMLResponse)
def viewings_page(slug: str, request: Request):
    return render_workspace(request, slug, "tenant_viewings.html")


@router.get("/t/{slug}/api/viewings")
def viewings_list(slug: str, request: Request, status: str | None = None, upcoming_only: bool = False):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    role_code = str(user.get("role_code") or user.get("role") or "").upper()
    return jsonable_encoder({
        "items": viewing_service.list_viewings(tenant, status=status, upcoming_only=upcoming_only),
        "stats": viewing_service.viewing_stats(tenant),
        "can_view_activity": role_code in {"OWNER", "ADMIN"},
    })


@router.get("/t/{slug}/api/viewings/{record_id}/activity")
def viewing_activity(slug: str, record_id: str, request: Request, source: str = "MANUAL"):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    role_code = str(user.get("role_code") or user.get("role") or "").upper()
    if role_code not in {"OWNER", "ADMIN"}:
        raise HTTPException(status_code=403, detail="Only workspace admins can view activity logs.")
    try:
        items = viewing_service.list_viewing_activity(tenant, record_id, source)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return jsonable_encoder({"items": items})


@router.get("/t/{slug}/api/brain-viewing-requests")
def brain_viewing_requests(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)
    users = [user for user in access_service.list_users(tenant)
             if str(user.get("status") or "").upper() == "ACTIVE"]
    return jsonable_encoder({"items": viewing_service.list_brain_requests(tenant), "users": users})


@router.post("/t/{slug}/api/brain-viewing-requests/{request_id}/assign")
async def brain_viewing_request_assign(slug: str, request_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    data = await request.json()
    try:
        row = viewing_service.assign_brain_request(
            tenant, str(user["id"]), request_id, data.get("assigned_to") or None,
        )
        return jsonable_encoder({"ok": True, "request": row})
    except ValueError as exc:
        raise HTTPException(status_code=404 if str(exc) == "Viewing request not found." else 400,
                            detail=str(exc))


@router.post("/t/{slug}/api/viewings")
async def viewing_create(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    try:
        row = viewing_service.create_viewing(tenant, str(user["id"]), await request.json())
        return jsonable_encoder({"ok": True, "viewing": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/t/{slug}/api/viewings/{viewing_id}")
async def viewing_update(slug: str, viewing_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    real_estate_required(tenant)
    try:
        row = viewing_service.update_viewing(tenant, str(user["id"]), viewing_id, await request.json())
        return jsonable_encoder({"ok": True, "viewing": row})
    except ValueError as exc:
        raise HTTPException(status_code=404 if str(exc) == "Viewing not found." else 400, detail=str(exc))


@router.get("/t/{slug}/api/viewing-options")
def viewing_options(slug: str, request: Request, lead_id: str | None = None,
                    include_property_id: str | None = None):
    tenant, _ = tenant_required(request, slug)
    real_estate_required(tenant)
    leads = lead_service.list_leads(tenant, limit=500)
    properties = (viewing_service.list_customer_shown_properties(
        tenant, lead_id, include_property_id,
    ) if lead_id else [])
    users = [user for user in access_service.list_users(tenant)
             if str(user.get("status") or "").upper() == "ACTIVE"]
    return jsonable_encoder({"leads": leads, "properties": properties, "users": users})


# -------------------- Phase 2D: Tasks --------------------
@router.get("/t/{slug}/tasks", response_class=HTMLResponse)
def tasks_page(slug: str, request: Request):
    try:
        tenant, user = tenant_required(request, slug)
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse(url=f"/t/{slug}/login", status_code=302)
        raise
    return templates.TemplateResponse(
        request=request,
        name="tenant_tasks.html",
        context={"tenant": tenant, "user": user},
    )


@router.get("/t/{slug}/api/tasks")
def tasks_list(
    slug: str,
    request: Request,
    q: str | None = None,
    status: str | None = None,
    priority: str | None = None,
):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder({
        "items": task_service.list_tasks(tenant, q=q, status=status, priority=priority),
        "stats": task_service.task_stats(tenant),
    })


@router.get("/t/{slug}/api/tasks/{task_id}")
def task_get(slug: str, task_id: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    row = task_service.get_task(tenant, task_id)
    if not row:
        raise HTTPException(status_code=404, detail="Task not found")
    return jsonable_encoder(row)


@router.post("/t/{slug}/api/tasks")
async def task_create(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        row = task_service.create_task(tenant, str(user["id"]), await request.json())
        return jsonable_encoder({"ok": True, "task": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/t/{slug}/api/tasks/{task_id}")
async def task_update(slug: str, task_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        row = task_service.update_task(tenant, str(user["id"]), task_id, await request.json())
        return jsonable_encoder({"ok": True, "task": row})
    except ValueError as exc:
        raise HTTPException(status_code=404 if str(exc) == "Task not found." else 400, detail=str(exc))


@router.patch("/t/{slug}/api/tasks/{task_id}/status")
async def task_status(slug: str, task_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    data = await request.json()
    try:
        row = task_service.update_task_status(
            tenant,
            str(user["id"]),
            task_id,
            data.get("status") or "",
        )
        return jsonable_encoder({"ok": True, "task": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# -------------------- Phase 2D: Conversations --------------------
@router.get("/t/{slug}/voice-test", response_class=HTMLResponse)
def voice_test_page(slug: str, request: Request):
    try:
        tenant, user = tenant_required(request, slug)
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse(url=f"/t/{slug}/login", status_code=302)
        raise
    return templates.TemplateResponse(
        request=request, name="tenant_voice_test.html",
        context={"tenant": tenant, "user": user,
                 "local_voice_status": local_voice.status(),
                 "local_brain_status": voice_test_service.local_brain_status(tenant)},
    )


@router.post("/t/{slug}/api/voice-test/sessions")
async def voice_test_start(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    data = await request.json()
    try:
        result = await run_in_threadpool(
            voice_test_service.start_session, tenant, user,
            customer_name=data.get("customer_name") or "",
            customer_phone=data.get("customer_phone") or "",
            customer_email=data.get("customer_email") or "",
            consent_to_recording=data.get("consent_to_recording") is True,
            direction=data.get("direction") or "INBOUND",
            language=data.get("language") or "en-US",
        )
        return jsonable_encoder({"ok": True, **result})
    except voice_test_service.VoiceTestError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/t/{slug}/api/voice-test/sessions/{call_id}/turn")
async def voice_test_turn(slug: str, call_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    data = await request.json()
    try:
        return jsonable_encoder(await run_in_threadpool(
            voice_test_service.run_turn, tenant, user,
            call_id=call_id, message=data.get("message") or "",
        ))
    except voice_test_service.VoiceTestError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/t/{slug}/api/voice-test/sessions/{call_id}/audio-turn")
async def voice_test_audio_turn(slug: str, call_id: str, request: Request,
                                audio: UploadFile = File(...)):
    tenant, user = tenant_required(request, slug)
    try:
        content = await audio.read(20 * 1024 * 1024 + 1)
        if len(content) > 20 * 1024 * 1024:
            raise voice_test_service.VoiceTestError("Record a short voice message (maximum 20 MB).")
        return jsonable_encoder(await run_in_threadpool(
            voice_test_service.run_audio_turn, tenant, user,
            call_id=call_id, audio=content,
        ))
    except voice_test_service.VoiceTestError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        await audio.close()


@router.post("/t/{slug}/api/voice-test/sessions/{call_id}/end")
def voice_test_end(slug: str, call_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    voice_test_service.end_session(tenant, user, call_id)
    return {"ok": True}


@router.websocket("/t/{slug}/api/voice-test/ws/{call_id}")
async def voice_test_realtime_ws(slug: str, call_id: str, websocket: WebSocket):
    import json as _json
    await websocket.accept()
    try:
        try:
            tenant = await run_in_threadpool(
                lambda: service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
            )
        except ValueError as exc:
            await websocket.send_json({"type": "error", "message": str(exc)})
            await websocket.close(code=4404)
            return

        session_slug = websocket.session.get("tenant_slug")
        user_id = websocket.session.get("tenant_user_id")
        if session_slug != tenant["slug"] or not user_id:
            await websocket.send_json({"type": "error", "message": "Authentication required."})
            await websocket.close(code=4401)
            return

        user = await run_in_threadpool(service.get_user, tenant, user_id)
        if not user or user.get("status") != "ACTIVE":
            await websocket.send_json({"type": "error", "message": "Authentication required."})
            await websocket.close(code=4401)
            return
        if not service.user_has_permission(user, "calls.manage"):
            await websocket.send_json({"type": "error", "message": "Permission required: calls.manage"})
            await websocket.close(code=4403)
            return

        def _load_call_for_ws():
            try:
                item = twilio_voice._voice_state(tenant, call_id)
            except Exception as exc:
                if getattr(exc, "sqlstate", None) == "22P02":
                    return None, None
                raise
            if not item:
                return None, None
            call_row, _voice = item
            if "created_by" in call_row and "campaign_name" in call_row:
                access_row = {
                    "created_by": call_row.get("created_by"),
                    "campaign_name": call_row.get("campaign_name"),
                    "status": call_row.get("status"),
                    "ended_at": call_row.get("ended_at"),
                }
            else:
                access_row = voice_test_service.get_call_access(tenant, call_id)
            return item, access_row

        item, access = await run_in_threadpool(_load_call_for_ws)
        if not item or not access:
            await websocket.send_json({"type": "error", "message": "Voice session not found."})
            await websocket.close(code=4404)
            return
        if (
            str(access.get("created_by") or "") != str(user["id"])
            or access.get("campaign_name") != "AGENTOS_BROWSER_VOICE_TEST"
        ):
            await websocket.send_json({"type": "error", "message": "This voice test session is not available to your account."})
            await websocket.close(code=4403)
            return
        if (
            str(access.get("status") or "").upper() in {"COMPLETED", "FAILED", "CANCELLED", "NO_ANSWER", "BUSY"}
            or access.get("ended_at") is not None
        ):
            await websocket.send_json({"type": "error", "message": "This voice test session has already ended."})
            await websocket.close(code=4409)
            return

        call, voice = item
        vstate = dict(voice.get("state") or {})
        host_hdr = websocket.headers.get("host") or ""
        proto_hdr = websocket.headers.get("x-forwarded-proto") or ("https" if host_hdr and not host_hdr.startswith("127.") else "http")
        public_base = f"{proto_hdr}://{host_hdr}" if host_hdr else settings.public_base_url
        call_ctx = {
            "call_id": call_id,
            "brain_session_id": str(call.get("brain_session_id") or ""),
            "direction": str(call.get("direction") or vstate.get("call_direction") or "INBOUND"),
            "language": str(vstate.get("call_language") or "en-US"),
            "customer_name": str(call.get("customer_name") or vstate.get("customer_name") or "Customer"),
            "customer_phone": str(call.get("customer_phone") or vstate.get("customer_phone") or ""),
            "customer_email": str(vstate.get("customer_email") or ""),
            "public_base_url": public_base,
        }
    except Exception as exc:
        await websocket.send_json({"type": "error", "message": str(exc)})
        await websocket.close(code=1011)
        return

    async def send_audio(pcm_bytes: bytes) -> None:
        await websocket.send_bytes(pcm_bytes)

    async def send_event(ev: dict) -> None:
        await websocket.send_json(ev)

    bridge = await run_in_threadpool(
        lambda: realtime_voice.create_voice_bridge(tenant, call_ctx, on_audio=send_audio, on_event=send_event)
    )
    greeting_task: asyncio.Task | None = None
    try:
        await bridge.connect()
        greeting_task = asyncio.create_task(bridge.trigger_greeting())
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            raw_bytes = msg.get("bytes")
            if raw_bytes:
                await bridge.send_pcm16(raw_bytes)
            elif msg.get("text"):
                try:
                    payload = _json.loads(msg["text"])
                except Exception:
                    payload = {"type": "text", "text": msg["text"]}
                if not isinstance(payload, dict):
                    continue
                msg_type = payload.get("type")
                if msg_type == "text" and payload.get("text"):
                    await bridge.send_text(str(payload["text"]))
                elif msg_type == "interrupt":
                    await bridge.interrupt()
                elif msg_type == "playback":
                    bridge.set_client_speaking(bool(payload.get("speaking")))
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        try:
            await websocket.send_json({"type": "error", "message": str(exc)})
        except Exception:
            pass
    finally:
        if greeting_task and not greeting_task.done():
            greeting_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await greeting_task
        await bridge.close()


@router.post("/t/{slug}/api/calls/auto-dial")
def calls_auto_dial(slug: str, request: Request, limit: int = 5):
    tenant, _ = tenant_required(request, slug)
    try:
        return jsonable_encoder({"ok": True, **twilio_voice.auto_dial_queued(tenant, limit=limit)})
    except twilio_voice.TwilioVoiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.websocket("/voice/twilio/{slug}/stream/{call_id}")
async def twilio_media_stream_ws(slug: str, call_id: str, websocket: WebSocket):
    import base64 as _b64
    import json as _json
    await websocket.accept()
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
        item = twilio_voice._voice_state(tenant, call_id)
        if not item:
            await websocket.close(code=4404)
            return
        call, voice = item
        vstate = dict(voice.get("state") or {})
        call_ctx = {
            "call_id": call_id,
            "brain_session_id": str(call.get("brain_session_id") or ""),
            "direction": str(call.get("direction") or "INBOUND"),
            "language": str(vstate.get("call_language") or "en-US"),
            "customer_name": str(call.get("customer_name") or "Caller"),
            "customer_phone": str(call.get("customer_phone") or ""),
        }
    except Exception:
        await websocket.close(code=1011)
        return

    stream_sid: list[str] = [""]

    async def send_twilio_audio(pcm24k: bytes) -> None:
        if not stream_sid[0] or not pcm24k:
            return
        mulaw = realtime_voice.pcm16_24k_to_mulaw8k(pcm24k)
        if not mulaw:
            return
        await websocket.send_text(_json.dumps({
            "event": "media",
            "streamSid": stream_sid[0],
            "media": {"payload": _b64.b64encode(mulaw).decode("ascii")},
        }))

    async def on_event(ev: dict) -> None:
        if ev.get("type") == "interrupted" and stream_sid[0]:
            await websocket.send_text(_json.dumps({"event": "clear", "streamSid": stream_sid[0]}))

    bridge = realtime_voice.GeminiLiveBridge(tenant, call_ctx, on_audio=send_twilio_audio, on_event=on_event)
    try:
        await bridge.connect()
        while True:
            raw = await websocket.receive_text()
            data = _json.loads(raw)
            ev_name = data.get("event")
            if ev_name == "start":
                stream_sid[0] = str((data.get("start") or {}).get("streamSid") or "")
                await bridge.trigger_greeting()
            elif ev_name == "media":
                payload_b64 = (data.get("media") or {}).get("payload") or ""
                if payload_b64:
                    pcm16k = realtime_voice.mulaw8k_to_pcm16_16k(_b64.b64decode(payload_b64))
                    await bridge.send_pcm16(pcm16k)
            elif ev_name == "stop":
                break
    except WebSocketDisconnect:
        pass
    finally:
        await bridge.close()


def _render_calls_page(slug: str, request: Request, module: str):
    try:
        tenant, user = tenant_required(request, slug)
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse(url=f"/t/{slug}/login", status_code=302)
        raise
    return templates.TemplateResponse(
        request=request,
        name="tenant_calls.html",
        context={
            "tenant": tenant,
            "user": user,
            "can_manage_calls": service.user_has_permission(user, "calls.manage"),
            "call_module": module,
        },
    )


@router.get("/t/{slug}/calls", include_in_schema=False)
def calls_page(slug: str):
    return RedirectResponse(url=f"/t/{slug}/calls/inbound", status_code=307)


@router.get("/t/{slug}/calls/inbound", response_class=HTMLResponse)
def inbound_calls_page(slug: str, request: Request):
    return _render_calls_page(slug, request, "inbound")


@router.get("/t/{slug}/calls/outbound", response_class=HTMLResponse)
def outbound_calls_page(slug: str, request: Request):
    return _render_calls_page(slug, request, "outbound")


@router.get("/t/{slug}/calls/recordings", response_class=HTMLResponse)
def call_recordings_page(slug: str, request: Request):
    try:
        tenant, user = tenant_required(request, slug)
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse(url=f"/t/{slug}/login", status_code=302)
        raise
    return templates.TemplateResponse(
        request=request,
        name="tenant_call_recordings.html",
        context={
            "tenant": tenant,
            "user": user,
            "can_manage_recordings": service.user_has_permission(user, "call_recordings.manage"),
        },
    )


@router.get("/t/{slug}/api/calls")
def calls_list(
    slug: str,
    request: Request,
    q: str | None = None,
    direction: str | None = None,
    status: str | None = None,
):
    tenant, _ = tenant_required(request, slug)
    try:
        return jsonable_encoder({
            "items": call_service.list_calls(tenant, q=q, direction=direction, status=status),
            "stats": call_service.call_stats(tenant, direction=direction),
        })
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/t/{slug}/api/calls/provider")
def calls_provider_status(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    provider = twilio_voice.status()
    byon = channel_service.get_voice_channel_with_secret(tenant)
    origin = str(request.base_url).rstrip("/")
    if byon and byon.get("phone_number"):
        cfg = byon.get("config") or {}
        provider["configured"] = True
        provider["provider"] = f"BYON {byon.get('provider') or 'SIP'}"
        provider["from_number"] = byon["phone_number"]
        provider["voice_profile"] = {
            "profile_name": cfg.get("voice_profile") or "Professional UAE Assistant",
            "language": cfg.get("language") or "en-AE",
            "ai_disclosure": cfg.get("ai_disclosure") or f"Hello, you are speaking with the AI assistant for {tenant.get('business_name')}.",
        }
        provider["inbound_webhook_url"] = f"{origin}/voice/twilio/{slug}/inbound"
        provider["inbound_status_url"] = f"{origin}/voice/twilio/{slug}/status"
    elif provider["configured"]:
        provider["inbound_webhook_url"] = twilio_voice.webhook_url(f"/voice/twilio/{slug}/inbound")
        provider["inbound_status_url"] = twilio_voice.webhook_url(f"/voice/twilio/{slug}/status")
        provider["voice_profile"] = {
            "profile_name": "Twilio Programmable Voice AI",
            "language": "en-US",
            "ai_disclosure": f"Hello, you are speaking with the AI assistant for {tenant.get('business_name')}. This call may be recorded.",
        }
    return jsonable_encoder(provider)


@router.post("/t/{slug}/api/calls")
async def call_create(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        row = call_service.create_call(tenant, str(user["id"]), await request.json())
        return jsonable_encoder({"ok": True, "call": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.patch("/t/{slug}/api/calls/{call_id}/status")
async def call_status_update(slug: str, call_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    data = await request.json()
    try:
        row = call_service.update_call_status(
            tenant, str(user["id"]), call_id, data.get("status") or "",
        )
        if not row:
            raise HTTPException(status_code=404, detail="Call record not found.")
        return jsonable_encoder({"ok": True, "call": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/t/{slug}/api/calls/{call_id}/attempt")
def outbound_call_attempt(slug: str, call_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        row = call_service.begin_outbound_attempt(tenant, str(user["id"]), call_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if not row:
        raise HTTPException(status_code=404, detail="Outbound call record not found.")
    if twilio_voice.status()["configured"]:
        try:
            result = twilio_voice.start_outbound(tenant, row)
            return jsonable_encoder({"ok": True, "provider": result, "call": row})
        except twilio_voice.TwilioVoiceError as exc:
            twilio_voice.update_status(tenant, call_id, call_sid="", provider_status="failed")
            raise HTTPException(status_code=502, detail=str(exc))
    phone = str(row["customer_phone"] or "")
    digits = "".join(char for char in phone if char.isdigit())
    tel_uri = f"tel:{'+' if phone.strip().startswith('+') else ''}{digits}"
    return jsonable_encoder({"ok": True, "call": row, "tel_uri": tel_uri})


def _twilio_public_request_url(request: Request) -> str:
    base = twilio_voice.settings.twilio_public_base_url.rstrip("/")
    query = f"?{request.url.query}" if request.url.query else ""
    return f"{base}{request.url.path}{query}"


async def _twilio_form(request: Request) -> dict[str, str]:
    form = await request.form()
    return {str(key): str(value) for key, value in form.multi_items()}


def _validate_twilio_request(request: Request, params: dict[str, str]) -> bool:
    if params.get("AccountSid") != twilio_voice.settings.twilio_account_sid:
        return False
    return twilio_voice.validate_signature(
        _twilio_public_request_url(request), params,
        request.headers.get("X-Twilio-Signature"),
    )


def _twiml(inner: str) -> Response:
    return Response(twilio_voice.xml_response(inner), media_type="application/xml")


@router.post("/voice/twilio/{slug}/inbound")
async def twilio_inbound_voice(slug: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    params = await _twilio_form(request)
    if not _validate_twilio_request(request, params):
        raise HTTPException(status_code=403, detail="Invalid telephony provider signature.")
    call_sid = params.get("CallSid", "")
    if not re.fullmatch(r"CA[0-9a-fA-F]{32}", call_sid):
        raise HTTPException(status_code=400, detail="Invalid provider call reference.")
    call = twilio_voice.upsert_inbound(tenant, call_sid=call_sid, caller=params.get("From", ""), called=params.get("To", ""))
    hello_url = escape(twilio_voice.webhook_url(f"/voice/twilio/{slug}/inbound/hello/{call['id']}"))
    inner = (f'<Gather input="speech" language="en-US" timeout="8" speechTimeout="auto" action="{hello_url}" method="POST"/>'
             '<Say voice="Polly.Joanna" language="en-US">I did not hear you. Please call again when you are ready. Goodbye.</Say><Hangup/>')
    return _twiml(inner)


@router.post("/voice/twilio/{slug}/inbound/hello/{call_id}")
async def twilio_inbound_hello(slug: str, call_id: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    params = await _twilio_form(request)
    if not _validate_twilio_request(request, params):
        raise HTTPException(status_code=403, detail="Invalid telephony provider signature.")
    item = twilio_voice._voice_state(tenant, call_id)
    if not item:
        return _twiml('<Say>This call is no longer available. Goodbye.</Say><Hangup/>')
    call, _ = item
    if call.get("call_sid") != params.get("CallSid"):
        raise HTTPException(status_code=403, detail="Call reference does not match.")

    # Do not store or forward the caller's opening until the recording notice has played.
    notice_url = escape(twilio_voice.webhook_url(f"/voice/twilio/{slug}/inbound/recording-notice/{call_id}"))
    business_name = escape(str(tenant.get("business_name") or "our office"))
    inner = (f'<Say voice="Polly.Joanna" language="en-US">Welcome to {business_name}. Thank you for calling. I am AgentOS, your virtual assistant.</Say>'
             f'<Redirect method="POST">{notice_url}</Redirect>')
    return _twiml(inner)


@router.post("/voice/twilio/{slug}/inbound/recording-notice/{call_id}")
async def twilio_inbound_recording_notice(slug: str, call_id: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    params = await _twilio_form(request)
    if not _validate_twilio_request(request, params):
        raise HTTPException(status_code=403, detail="Invalid telephony provider signature.")
    item = twilio_voice._voice_state(tenant, call_id)
    if not item:
        return _twiml('<Say>This call is no longer available. Goodbye.</Say><Hangup/>')
    call, _ = item
    if call.get("call_sid") != params.get("CallSid"):
        raise HTTPException(status_code=403, detail="Call reference does not match.")

    continue_url = twilio_voice.webhook_url(f"/voice/twilio/{slug}/inbound/continue/{call_id}")
    inner = ('<Say voice="Polly.Joanna" language="en-US">Please be advised that this call will be recorded for quality assurance and training purposes. '
             'Your conversation may also be transcribed and stored in AgentOS Communication. To continue, please stay on the line. '
             'You may hang up now if you do not wish to proceed.</Say>'
             f'<Redirect method="POST">{continue_url}</Redirect>')
    return _twiml(inner)


@router.get("/voice/twilio/{slug}/recording-beep.wav")
def twilio_recording_beep(slug: str):
    if not service.get_tenant_by_slug(slug):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return Response(
        content=twilio_voice.recording_beep_wav(),
        media_type="audio/wav",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.post("/voice/twilio/{slug}/inbound/continue/{call_id}")
async def twilio_inbound_continue(slug: str, call_id: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    params = await _twilio_form(request)
    if not _validate_twilio_request(request, params):
        raise HTTPException(status_code=403, detail="Invalid telephony provider signature.")
    item = twilio_voice._voice_state(tenant, call_id)
    if not item:
        return _twiml('<Say>This call is no longer available. Goodbye.</Say><Hangup/>')
    call, _ = item
    if call.get("call_sid") != params.get("CallSid"):
        raise HTTPException(status_code=403, detail="Call reference does not match.")

    twilio_voice.grant_speech_consent(tenant, call_id)
    recording_url = twilio_voice.webhook_url(f"/voice/twilio/{slug}/recording/{call_id}")
    try:
        twilio_voice.start_call_recording(params.get("CallSid", ""), recording_url)
    except twilio_voice.TwilioVoiceError:
        return _twiml('<Say voice="Polly.Joanna" language="en-US">I am sorry, I could not start call recording, so I cannot continue. Please contact our team. Goodbye.</Say><Hangup/>')

    beep_url = escape(twilio_voice.webhook_url(f"/voice/twilio/{slug}/recording-beep.wav"))
    ws_base = twilio_voice.webhook_url(f"/voice/twilio/{slug}/stream/{call_id}").replace("https://", "wss://").replace("http://", "ws://")
    inner = (f'<Play loop="1">{beep_url}</Play>'
             f'<Connect><Stream url="{escape(ws_base)}" /></Connect>')
    return _twiml(inner)


@router.post("/voice/twilio/{slug}/outbound/{call_id}")
async def twilio_outbound_voice(slug: str, call_id: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    params = await _twilio_form(request)
    if not _validate_twilio_request(request, params):
        raise HTTPException(status_code=403, detail="Invalid telephony provider signature.")
    item = twilio_voice._voice_state(tenant, call_id)
    if not item:
        return _twiml('<Say>This call is no longer available. Goodbye.</Say><Hangup/>')
    call, _ = item
    if call.get("call_sid") and call["call_sid"] != params.get("CallSid"):
        raise HTTPException(status_code=403, detail="Call reference does not match.")
    consent_url = twilio_voice.webhook_url(f"/voice/twilio/{slug}/consent/{call_id}")
    customer_name = escape(str(call.get("customer_name") or "there").split()[0])
    business_name = escape(str(tenant.get("business_name") or "our real estate team"))
    inner = (f'<Gather input="dtmf" numDigits="1" timeout="8" action="{consent_url}" method="POST">'
             f'<Say voice="Polly.Joanna" language="en-US">Hi {customer_name}, this is the AI real estate assistant calling from {business_name}. '
             'I can help with property details, viewings, or your real estate questions. This call may be audio recorded, and speech may be transcribed and stored. '
             'To consent and continue in English, press 1. '
             'Otherwise, you can hang up.</Say></Gather>'
             '<Say voice="Polly.Joanna" language="en-US">No selection was received. Goodbye.</Say><Hangup/>')
    return _twiml(inner)


@router.post("/voice/twilio/{slug}/consent/{call_id}")
async def twilio_voice_consent(slug: str, call_id: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    params = await _twilio_form(request)
    if not _validate_twilio_request(request, params):
        raise HTTPException(status_code=403, detail="Invalid telephony provider signature.")
    item = twilio_voice._voice_state(tenant, call_id)
    if not item:
        return _twiml('<Say>This call is no longer available. Goodbye.</Say><Hangup/>')
    call, _ = item
    if call.get("call_sid") and call["call_sid"] != params.get("CallSid"):
        raise HTTPException(status_code=403, detail="Call reference does not match.")
    if params.get("Digits") != "1":
        return _twiml('<Say voice="Polly.Joanna" language="en-US">That is fine. No audio recording or speech transcript will be stored. Goodbye.</Say><Hangup/>')
    twilio_voice.grant_speech_consent(tenant, call_id)
    recording_url = twilio_voice.webhook_url(f"/voice/twilio/{slug}/recording/{call_id}")
    try:
        twilio_voice.start_call_recording(params.get("CallSid", ""), recording_url)
    except twilio_voice.TwilioVoiceError:
        return _twiml('<Say voice="Polly.Joanna" language="en-US">I am sorry, I could not start the call recording, so I cannot continue this test call. Please contact our team. Goodbye.</Say><Hangup/>')
    business_name = escape(str(tenant.get("business_name") or "our office"))
    beep_url = escape(twilio_voice.webhook_url(f"/voice/twilio/{slug}/recording-beep.wav"))
    ws_base = twilio_voice.webhook_url(f"/voice/twilio/{slug}/stream/{call_id}").replace("https://", "wss://").replace("http://", "ws://")
    inner = (f'<Say voice="Polly.Joanna" language="en-US">Hello, welcome to {business_name}. This call is now being recorded for quality and training purposes.</Say>'
             f'<Play loop="1">{beep_url}</Play>'
             f'<Connect><Stream url="{escape(ws_base)}" /></Connect>')
    return _twiml(inner)


@router.post("/voice/twilio/{slug}/speech/{call_id}")
async def twilio_voice_speech(slug: str, call_id: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    params = await _twilio_form(request)
    if not _validate_twilio_request(request, params):
        raise HTTPException(status_code=403, detail="Invalid telephony provider signature.")
    item = twilio_voice._voice_state(tenant, call_id)
    if not item:
        return _twiml('<Say>This call is no longer available. Goodbye.</Say><Hangup/>')
    call, voice = item
    if call.get("call_sid") != params.get("CallSid"):
        raise HTTPException(status_code=403, detail="Call reference does not match.")
    if not (call.get("consent_notice_given") and call.get("recording_consent_obtained")):
        return _twiml('<Say>Speech recognition was not enabled because consent was not recorded. Goodbye.</Say><Hangup/>')
    utterance = str(params.get("SpeechResult") or "").strip()[:5000]
    if not utterance:
        return _twiml('<Gather input="speech" language="en-US" timeout="6" speechTimeout="auto" action="' +
                      twilio_voice.webhook_url(f"/voice/twilio/{slug}/speech/{call_id}") +
                      '" method="POST"><Say voice="Polly.Joanna" language="en-US">Sorry, I did not catch that. Please say it again.</Say></Gather><Hangup/>')
    if not twilio_voice.begin_voice_turn(tenant, call_id, utterance):
        poll_url = twilio_voice.webhook_url(f"/voice/twilio/{slug}/result/{call_id}?attempt=1")
        return _twiml(f'<Pause length="2"/><Redirect method="POST">{poll_url}</Redirect>')
    worker = threading.Thread(target=_run_twilio_brain_turn, args=(tenant, call, voice, call_id, utterance), daemon=True)
    worker.start()
    poll_url = twilio_voice.webhook_url(f"/voice/twilio/{slug}/result/{call_id}?attempt=1")
    return _twiml(f'<Pause length="2"/><Redirect method="POST">{poll_url}</Redirect>')


def _run_twilio_brain_turn(tenant: dict[str, Any], call: dict[str, Any], voice: dict[str, Any], call_id: str, utterance: str) -> None:
    try:
        result = agent_runtime.run_turn(
            tenant=tenant,
            session={"id": str(call["brain_session_id"]), "linked_lead_id": None, "customer_name": call["customer_name"],
                     "identity_json": {"full_name": call["customer_name"], "phone": call["customer_phone"]},
                     "channel": "VOICE", "direction": call["direction"]},
            current_state=dict(voice.get("state") or {"customer_phone": call["customer_phone"]}),
            history=list(voice.get("history") or []),
            customer_message=utterance,
        )
        reply = str(result.get("brain_reply") or "I could not find a reliable answer just now. Would you like our team to call you back?")[:2500]
        twilio_voice.save_turn(tenant, call_id, user_text=utterance, brain_reply=reply, state=dict(result.get("state") or {}))
    except Exception:
        twilio_voice.save_turn(
            tenant, call_id, user_text=utterance,
            brain_reply="I am sorry, I could not retrieve that information just now. Please contact our team for help.",
            state=dict(voice.get("state") or {}),
        )


@router.post("/voice/twilio/{slug}/result/{call_id}")
async def twilio_voice_result(slug: str, call_id: str, request: Request, attempt: int = Query(0, ge=0, le=10)):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    params = await _twilio_form(request)
    if not _validate_twilio_request(request, params):
        raise HTTPException(status_code=403, detail="Invalid telephony provider signature.")
    item = twilio_voice._voice_state(tenant, call_id)
    if not item:
        return _twiml('<Say>This call is no longer available. Goodbye.</Say><Hangup/>')
    call, voice = item
    if call.get("call_sid") != params.get("CallSid"):
        raise HTTPException(status_code=403, detail="Call reference does not match.")
    history = list(voice.get("history") or [])
    if not voice.get("pending") and history:
        reply = next((str(item.get("content") or "") for item in reversed(history) if item.get("role") == "ASSISTANT"), "I am sorry, I could not retrieve that information just now.")
        speech_url = twilio_voice.webhook_url(f"/voice/twilio/{slug}/speech/{call_id}")
        inner = (f'<Gather input="speech" language="en-US" timeout="6" speechTimeout="auto" action="{speech_url}" method="POST">'
                 f'<Say voice="Polly.Joanna" language="en-US">{escape(reply[:2500])}</Say></Gather>'
                 '<Say voice="Polly.Joanna" language="en-US">Thank you for speaking with us. Goodbye.</Say><Hangup/>')
        return _twiml(inner)
    if attempt >= 8:
        return _twiml('<Say>I am sorry, this is taking longer than expected. Please contact our team for help. Goodbye.</Say><Hangup/>')
    next_url = twilio_voice.webhook_url(f"/voice/twilio/{slug}/result/{call_id}?attempt={attempt + 1}")
    return _twiml(f'<Pause length="2"/><Redirect method="POST">{next_url}</Redirect>')


@router.post("/voice/twilio/{slug}/recording/{call_id}")
async def twilio_recording_status(slug: str, call_id: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    params = await _twilio_form(request)
    if not _validate_twilio_request(request, params):
        raise HTTPException(status_code=403, detail="Invalid telephony provider signature.")
    twilio_voice.save_recording_pointer(
        tenant, call_id, call_sid=params.get("CallSid", ""),
        recording_sid=params.get("RecordingSid", ""), status=params.get("RecordingStatus", ""),
    )
    return Response(status_code=204)


@router.post("/voice/twilio/{slug}/status/{call_id}")
async def twilio_voice_status_callback(slug: str, call_id: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    params = await _twilio_form(request)
    if not _validate_twilio_request(request, params):
        raise HTTPException(status_code=403, detail="Invalid telephony provider signature.")
    twilio_voice.update_status(tenant, call_id, call_sid=params.get("CallSid", ""),
                               provider_status=params.get("CallStatus", ""), duration=params.get("CallDuration"))
    return Response(status_code=204)


@router.post("/voice/twilio/{slug}/status")
async def twilio_inbound_status_callback(slug: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    params = await _twilio_form(request)
    if not _validate_twilio_request(request, params):
        raise HTTPException(status_code=403, detail="Invalid telephony provider signature.")
    twilio_voice.update_status_by_sid(tenant, call_sid=params.get("CallSid", ""),
                                      provider_status=params.get("CallStatus", ""), duration=params.get("CallDuration"))
    return Response(status_code=204)


@router.get("/t/{slug}/api/call-recordings")
def call_recordings_list(slug: str, request: Request, q: str | None = None):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder({"items": call_service.list_recordings(tenant, q=q)})


@router.get("/t/{slug}/api/call-recordings/{call_id}")
def call_recording_detail(slug: str, call_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    row = call_service.get_recording_detail(tenant, str(user["id"]), call_id)
    if not row:
        raise HTTPException(status_code=404, detail="Recording or transcript not found, expired, or no longer available.")
    return jsonable_encoder(row)


@router.get("/t/{slug}/api/call-recordings/{call_id}/audio")
def call_recording_audio(slug: str, call_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    uri = call_service.get_recording_media_uri(tenant, str(user["id"]), call_id)
    if not uri:
        raise HTTPException(status_code=404, detail="No consented call recording is available.")
    if uri.startswith("agentos-local://voice-test/"):
        media = local_voice.get_voice_test_recording(tenant, call_id, uri)
        if not media:
            raise HTTPException(status_code=404, detail="The saved local voice recording is not available.")
        return Response(
            content=media, media_type="audio/wav",
            headers={"Cache-Control": "private, no-store", "Content-Disposition": "inline"},
        )
    try:
        media = twilio_voice.fetch_recording_media(uri)
    except twilio_voice.TwilioVoiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return Response(
        content=media, media_type="audio/mpeg",
        headers={"Cache-Control": "private, no-store", "Content-Disposition": "inline"},
    )


@router.patch("/t/{slug}/api/call-recordings/{call_id}/redact")
def call_recording_redact(slug: str, call_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    row = call_service.redact_recording(tenant, str(user["id"]), call_id)
    if not row:
        raise HTTPException(status_code=404, detail="Recording or transcript not found.")
    local_voice.delete_voice_test_recording(tenant, call_id)
    return jsonable_encoder({"ok": True, **row})


@router.get("/t/{slug}/conversations", response_class=HTMLResponse)
def conversations_page(slug: str, request: Request):
    try:
        tenant, user = tenant_required(request, slug)
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse(url=f"/t/{slug}/login", status_code=302)
        raise
    return templates.TemplateResponse(
        request=request,
        name="tenant_conversations.html",
        context={"tenant": tenant, "user": user},
    )


@router.get("/t/{slug}/api/conversations")
def conversations_list(
    slug: str,
    request: Request,
    q: str | None = None,
    status: str | None = None,
):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder({
        "items": conversation_service.list_conversations(tenant, q=q, status=status),
        "stats": conversation_service.conversation_stats(tenant),
    })


@router.get("/t/{slug}/api/brain-conversations")
def brain_conversations_list(
    slug: str, request: Request, q: str | None = None, status: str | None = None,
):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder({"items": conversation_service.list_brain_conversations(
        tenant, q=q, status=status,
    )})


@router.post("/t/{slug}/api/conversations")
async def conversation_create(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        row = conversation_service.create_conversation(
            tenant,
            str(user["id"]),
            await request.json(),
        )
        return jsonable_encoder({"ok": True, "conversation": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/t/{slug}/api/conversations/{conversation_id}/messages")
def conversation_messages(slug: str, conversation_id: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    if not conversation_service.get_conversation(tenant, conversation_id):
        raise HTTPException(status_code=404, detail="Conversation not found")
    return jsonable_encoder({
        "items": conversation_service.list_messages(tenant, conversation_id)
    })


@router.get("/t/{slug}/api/brain-conversations/{session_id}/messages")
def brain_conversation_messages(
    slug: str,
    session_id: str,
    request: Request,
    limit: int = 100,
    offset: int = 0,
    session_ids: list[str] | None = Query(default=None),
):
    tenant, _ = tenant_required(request, slug)
    page = conversation_service.list_brain_messages(
        tenant, session_id, limit=limit, offset=offset, session_ids=session_ids,
    )
    if not page["items"] and offset == 0:
        # Empty but valid Website sessions still need an explicit existence check.
        rows = conversation_service.list_brain_conversations(tenant, limit=500)
        if not any(str(row["id"]) == str(session_id) for row in rows):
            raise HTTPException(status_code=404, detail="Website conversation not found")
    return jsonable_encoder(page)


@router.post("/t/{slug}/api/conversations/{conversation_id}/messages")
async def conversation_message_create(slug: str, conversation_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        row = conversation_service.add_message(
            tenant,
            str(user["id"]),
            user["full_name"],
            conversation_id,
            await request.json(),
        )
        return jsonable_encoder({"ok": True, "message": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.patch("/t/{slug}/api/conversations/{conversation_id}/status")
async def conversation_status(slug: str, conversation_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    data = await request.json()
    try:
        row = conversation_service.update_conversation_status(
            tenant,
            str(user["id"]),
            conversation_id,
            data.get("status") or "",
        )
        return jsonable_encoder({"ok": True, "conversation": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# -------------------- Phase 2E: Users & RBAC --------------------
@router.get("/t/{slug}/users", response_class=HTMLResponse)
def users_page(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    return templates.TemplateResponse(
        request=request,
        name="tenant_users.html",
        context={"tenant": tenant, "user": user},
    )


@router.get("/t/{slug}/roles", response_class=HTMLResponse)
def roles_page(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    return templates.TemplateResponse(
        request=request,
        name="tenant_roles.html",
        context={"tenant": tenant, "user": user},
    )


@router.get("/t/{slug}/api/access/summary")
def access_summary(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder(access_service.access_summary(tenant))


@router.get("/t/{slug}/api/permissions")
def permissions_list(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder(access_service.list_permissions(tenant))


@router.get("/t/{slug}/api/roles")
def roles_list(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder(access_service.list_roles(tenant))


@router.get("/t/{slug}/api/roles/{role_id}")
def role_get(slug: str, role_id: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    row = access_service.get_role(tenant, role_id)
    if not row:
        raise HTTPException(status_code=404, detail="Role not found")
    return jsonable_encoder(row)


@router.post("/t/{slug}/api/roles")
async def role_create(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        row = access_service.create_role(
            tenant,
            str(user["id"]),
            await request.json(),
        )
        return jsonable_encoder({"ok": True, "role": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/t/{slug}/api/roles/{role_id}")
async def role_update(slug: str, role_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        row = access_service.update_role(
            tenant,
            str(user["id"]),
            role_id,
            await request.json(),
        )
        return jsonable_encoder({"ok": True, "role": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/t/{slug}/api/users")
def users_list(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder({
        "items": access_service.list_users(tenant),
        "summary": access_service.access_summary(tenant),
        "roles": access_service.list_roles(tenant),
    })


@router.post("/t/{slug}/api/users")
async def user_create(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        row = access_service.create_user(
            tenant,
            str(user["id"]),
            await request.json(),
        )
        return jsonable_encoder({"ok": True, "user": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/t/{slug}/api/users/{target_user_id}")
async def user_update(slug: str, target_user_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        row = access_service.update_user(
            tenant,
            str(user["id"]),
            target_user_id,
            await request.json(),
        )
        return jsonable_encoder({"ok": True, "user": row})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/t/{slug}/api/users/{target_user_id}/reset-password")
async def user_reset_password(slug: str, target_user_id: str, request: Request):
    tenant, user = tenant_required(request, slug)
    data = await request.json()
    try:
        access_service.reset_user_password(
            tenant,
            str(user["id"]),
            target_user_id,
            data.get("password") or "",
        )
        return {"ok": True}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/t/{slug}/api/users/invite")
async def user_invite_create(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    data = await request.json()
    from backend.website import auth_service
    from backend.website.domains import marketing_url
    base = marketing_url(request, "/").rstrip("/")
    if not base:
        base = f"{request.url.scheme}://{request.headers.get('host', '127.0.0.1:8000')}"
    try:
        res = await run_in_threadpool(
            auth_service.create_team_invite,
            tenant,
            str(user["id"]),
            data,
            base,
        )
        return jsonable_encoder(res)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# -------------------- Phase 2F: Human AI Brain --------------------
@router.get("/t/{slug}/brain", response_class=HTMLResponse)
def brain_page(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    return templates.TemplateResponse(
        request=request,
        name="tenant_brain.html",
        context={"tenant": tenant, "user": user},
    )


@router.get("/t/{slug}/api/brain/settings")
def brain_settings_get(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder(brain_service.get_settings(tenant))


@router.put("/t/{slug}/api/brain/settings")
async def brain_settings_save(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    try:
        return jsonable_encoder(
            brain_service.save_settings(
                tenant,
                await request.json(),
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/t/{slug}/api/brain/test-provider")
def brain_provider_test(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    try:
        return jsonable_encoder(brain_service.test_provider(tenant))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/t/{slug}/api/brain/chat")
async def brain_chat(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    data = await request.json()

    try:
        result = brain_service.chat(
            tenant,
            user,
            data.get("message") or "",
            data.get("session_id") or None,
        )
        return jsonable_encoder(result)

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"AgentOS Brain failed: {exc}",
        )


# -------------------- Phase 3: BYON Channels, Workspace Settings & Notifications --------------------
@router.get("/t/{slug}/channels", response_class=HTMLResponse)
def channels_page(slug: str, request: Request):
    return render_workspace(request, slug, "tenant_channels.html")


@router.get("/t/{slug}/api/channels")
def channels_list(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    base_url = str(request.base_url).rstrip("/")
    return jsonable_encoder({"channels": channel_service.list_tenant_channels(tenant, base_url=base_url)})


@router.put("/t/{slug}/api/channels/{channel_type}")
async def channel_save(slug: str, channel_type: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    base_url = str(request.base_url).rstrip("/")
    try:
        saved = channel_service.save_tenant_channel(
            tenant,
            channel_type,
            await request.json(),
            base_url=base_url,
        )
        return jsonable_encoder({"ok": True, "channel": saved})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/t/{slug}/api/channels/{channel_type}/test")
def channel_test(slug: str, channel_type: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    base_url = str(request.base_url).rstrip("/")
    try:
        return jsonable_encoder(channel_service.test_tenant_channel(tenant, channel_type, base_url=base_url))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/t/{slug}/settings", response_class=HTMLResponse)
def workspace_settings_page(slug: str, request: Request):
    return render_workspace(request, slug, "tenant_settings.html")


@router.get("/t/{slug}/api/settings")
def workspace_settings_get(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder(settings_service.get_workspace_settings(tenant))


@router.put("/t/{slug}/api/settings")
async def workspace_settings_save(slug: str, request: Request):
    tenant, user = tenant_required(request, slug)
    try:
        saved = settings_service.save_workspace_settings(tenant, str(user["id"]), await request.json())
        return jsonable_encoder({"ok": True, **saved})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/t/{slug}/api/settings/logo")
async def workspace_logo_upload(slug: str, request: Request, file: UploadFile = File(...)):
    tenant, _ = tenant_required(request, slug)
    filename = (file.filename or "logo.png").strip().lower()
    ext = ".png"
    for candidate in (".png", ".jpg", ".jpeg", ".webp", ".svg"):
        if filename.endswith(candidate):
            ext = candidate
            break
    content = await file.read()
    if not content or len(content) > 4 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Logo image must be under 4 MB.")

    brand_dir = ROOT / "storage" / "media" / "tenants" / str(tenant["id"]) / "branding"
    brand_dir.mkdir(parents=True, exist_ok=True)
    out_file = brand_dir / f"company_logo{ext}"
    out_file.write_bytes(content)
    logo_url = f"/media/tenants/{tenant['id']}/branding/company_logo{ext}"

    from backend.core.db import master_conn
    from backend.website import auth_service
    auth_service.ensure_phase4_schema()
    with master_conn() as conn:
        conn.execute(
            "UPDATE platform_tenants SET logo_url=%s, updated_at=NOW() WHERE id=%s",
            (logo_url, tenant["id"]),
        )
    return {"ok": True, "logo_url": logo_url}


@router.get("/t/{slug}/api/notifications")
def workspace_notifications(slug: str, request: Request):
    tenant, _ = tenant_required(request, slug)
    return jsonable_encoder(settings_service.list_notifications(tenant))


@router.get("/t/{slug}/schedule/{token}", response_class=HTMLResponse)
def public_viewing_schedule_page(slug: str, token: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    schedule = delivery_service.get_viewing_schedule_by_token(tenant, token)
    if not schedule:
        raise HTTPException(status_code=404, detail="Viewing schedule link not found.")
    return templates.TemplateResponse(
        request=request,
        name="public_viewing_schedule.html",
        context={"tenant": tenant, "schedule": schedule},
    )


@router.post("/t/{slug}/schedule/{token}/time")
async def public_viewing_schedule_update_time(slug: str, token: str, request: Request):
    try:
        tenant = service.ensure_workspace_ready(service.get_tenant_by_slug(slug))
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    data = await request.json()
    ok = delivery_service.update_viewing_schedule_time(tenant, token, data.get("preferred_time_text") or "")
    if not ok:
        raise HTTPException(status_code=400, detail="Invalid schedule link or preferred time.")
    return {"ok": True}
