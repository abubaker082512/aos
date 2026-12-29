"""Public website, universal login/signup, invite & enquiry routes for agentosbynextio.com."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from backend.core.config import ROOT, settings
from backend.tenant import service as tenant_service
from backend.website import auth_service, blog_data
from backend.website.domains import app_url, classify_host, marketing_url

router = APIRouter()
templates = Jinja2Templates(directory=str(ROOT / "backend/templates"))


def _base_ctx(request: Request, active_nav: str = "", extra: dict | None = None) -> dict:
    ctx = {
        "request": request,
        "active_nav": active_nav,
        "public_domain": settings.public_site_domain,
        "app_domain": settings.app_subdomain,
        "host_mode": classify_host(request),
        "session_slug": request.session.get("tenant_slug"),
        "app_url": lambda p: app_url(request, p),
        "marketing_url": lambda p: marketing_url(request, p),
    }
    if extra:
        ctx.update(extra)
    return ctx


def _set_workspace_session(request: Request, workspace: dict, workspaces: list[dict]) -> None:
    request.session.clear()
    request.session["tenant_slug"] = workspace["slug"]
    request.session["tenant_user_id"] = str(workspace["user_id"])
    request.session["user_email"] = workspace.get("user_email") or ""
    request.session["available_workspaces"] = [
        {
            "slug": w["slug"],
            "business_name": w["business_name"],
            "role_code": w.get("role_code") or "AGENT",
            "logo_url": w.get("logo_url"),
        }
        for w in (workspaces or [workspace])
    ]


@router.get("/", response_class=HTMLResponse)
def home_or_app_root(request: Request):
    mode = classify_host(request)
    if mode == "app":
        active_slug = request.session.get("tenant_slug")
        active_uid = request.session.get("tenant_user_id")
        if active_slug and active_uid:
            return RedirectResponse(url=f"/t/{active_slug}/", status_code=302)
        if request.session.get("platform_admin_id"):
            return RedirectResponse(url="/platform", status_code=302)
        return RedirectResponse(url=marketing_url(request, "/login"), status_code=302)

    return templates.TemplateResponse(
        request=request,
        name="public_home_dark_v2.html",
        context=_base_ctx(
            request,
            active_nav="home",
            extra={"latest_posts": blog_data.BLOG_POSTS[:3]},
        ),
    )


@router.get("/dark", response_class=HTMLResponse)
@router.get("/home-dark", response_class=HTMLResponse)
def home_dark_preview(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_home_dark_v2.html",
        context=_base_ctx(
            request,
            active_nav="home",
            extra={"latest_posts": blog_data.BLOG_POSTS[:3]},
        ),
    )


@router.get("/light", response_class=HTMLResponse)
def home_light_archive(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_home.html",
        context=_base_ctx(request, active_nav="home"),
    )


@router.get("/features", response_class=HTMLResponse)
@router.get("/product", response_class=HTMLResponse)
def features_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_features.html",
        context=_base_ctx(request, active_nav="features"),
    )


@router.get("/industries", response_class=HTMLResponse)
def industries_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_industries.html",
        context=_base_ctx(request, active_nav="industries"),
    )


@router.get("/about", response_class=HTMLResponse)
def about_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_about.html",
        context=_base_ctx(request, active_nav="about"),
    )


@router.get("/contact", response_class=HTMLResponse)
def contact_page(request: Request, type: str = Query(default="demo")):
    enq_type = (type or "demo").strip().lower()
    if enq_type not in {"demo", "access", "business", "investor"}:
        enq_type = "demo"
    return templates.TemplateResponse(
        request=request,
        name="public_contact.html",
        context=_base_ctx(request, active_nav="contact", extra={"enquiry_type": enq_type}),
    )


@router.get("/blog", response_class=HTMLResponse)
def blog_index_page(request: Request):
    featured = next((p for p in blog_data.BLOG_POSTS if p.get("featured")), blog_data.BLOG_POSTS[0])
    return templates.TemplateResponse(
        request=request,
        name="public_blog.html",
        context=_base_ctx(
            request,
            active_nav="blog",
            extra={
                "categories": blog_data.BLOG_CATEGORIES,
                "active_category": "all",
                "active_category_name": "",
                "featured_post": featured,
                "posts": blog_data.BLOG_POSTS,
            },
        ),
    )


@router.get("/blog/category/{category_slug}", response_class=HTMLResponse)
def blog_category_page(category_slug: str, request: Request):
    clean_cat = (category_slug or "all").strip().lower()
    cat_obj = next((c for c in blog_data.BLOG_CATEGORIES if c["slug"] == clean_cat), None)
    if not cat_obj:
        raise HTTPException(status_code=404, detail="Blog category not found")
    filtered = blog_data.BLOG_POSTS if clean_cat == "all" else [
        p for p in blog_data.BLOG_POSTS if p["category_slug"] == clean_cat
    ]
    return templates.TemplateResponse(
        request=request,
        name="public_blog.html",
        context=_base_ctx(
            request,
            active_nav="blog",
            extra={
                "categories": blog_data.BLOG_CATEGORIES,
                "active_category": clean_cat,
                "active_category_name": cat_obj["name"] if clean_cat != "all" else "",
                "featured_post": None,
                "posts": filtered,
            },
        ),
    )


@router.get("/blog/{slug}", response_class=HTMLResponse)
def blog_post_page(slug: str, request: Request):
    post = blog_data.get_post_by_slug(slug)
    if not post:
        raise HTTPException(status_code=404, detail="Article not found")
    return templates.TemplateResponse(
        request=request,
        name="public_blog_post.html",
        context=_base_ctx(
            request,
            active_nav="blog",
            extra={
                "post": post,
                "related_posts": blog_data.get_related_posts(post, limit=3),
            },
        ),
    )


@router.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml(request: Request):
    base = f"https://{settings.public_site_domain}"
    urls = [
        "/",
        "/features",
        "/industries",
        "/pricing",
        "/security",
        "/blog",
        "/about",
        "/contact",
        "/login",
        "/signup",
        "/terms",
        "/privacy",
        "/refund-policy",
    ]
    for cat in blog_data.BLOG_CATEGORIES:
        if cat["slug"] != "all":
            urls.append(f"/blog/category/{cat['slug']}")
    for post in blog_data.BLOG_POSTS:
        urls.append(f"/blog/{post['slug']}")

    xml_entries = "".join(
        f"<url><loc>{base}{u}</loc><changefreq>{'weekly' if u in {'/', '/blog'} else 'monthly'}</changefreq></url>"
        for u in urls
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{xml_entries}</urlset>"
    )
    return Response(content=xml, media_type="application/xml")


@router.get("/robots.txt", include_in_schema=False)
def robots_txt():
    body = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /t/\n"
        "Disallow: /platform\n"
        "Disallow: /api/\n"
        f"Sitemap: https://{settings.public_site_domain}/sitemap.xml\n"
    )
    return PlainTextResponse(body)


@router.get("/pricing", response_class=HTMLResponse)
def pricing_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_pricing.html",
        context=_base_ctx(request, active_nav="pricing"),
    )


@router.get("/security", response_class=HTMLResponse)
def security_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_security.html",
        context=_base_ctx(request, active_nav="security"),
    )


@router.get("/terms", response_class=HTMLResponse)
def terms_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_legal.html",
        context=_base_ctx(request, active_nav="legal", extra={"legal_doc": "terms"}),
    )


@router.get("/privacy", response_class=HTMLResponse)
def privacy_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_legal.html",
        context=_base_ctx(request, active_nav="legal", extra={"legal_doc": "privacy"}),
    )


@router.get("/refund-policy", response_class=HTMLResponse)
def refund_policy_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_legal.html",
        context=_base_ctx(request, active_nav="legal", extra={"legal_doc": "refund"}),
    )


@router.get("/login", response_class=HTMLResponse)
def universal_login_page(
    request: Request,
    workspace: str = Query(default=""),
):
    prefilled_tenant = None
    clean_ws = (workspace or "").strip().lower()
    if clean_ws:
        try:
            prefilled_tenant = tenant_service.get_tenant_by_slug(clean_ws)
        except Exception:
            prefilled_tenant = None

    return templates.TemplateResponse(
        request=request,
        name="public_login.html",
        context=_base_ctx(
            request,
            active_nav="login",
            extra={
                "prefilled_slug": clean_ws,
                "prefilled_tenant": prefilled_tenant,
            },
        ),
    )


@router.get("/signup", response_class=HTMLResponse)
def company_signup_page(
    request: Request,
    plan: str = Query(default="trial"),
    industry: str = Query(default="real_estate"),
):
    clean_plan = (plan or "trial").strip().lower()
    if clean_plan not in {"trial", "starter", "growth", "enterprise"}:
        clean_plan = "trial"
    clean_ind = (industry or "real_estate").strip().lower()
    if clean_ind not in {"real_estate", "medical", "general"}:
        clean_ind = "real_estate"
    return templates.TemplateResponse(
        request=request,
        name="public_signup.html",
        context=_base_ctx(
            request,
            active_nav="signup",
            extra={"selected_plan": clean_plan, "selected_industry": clean_ind},
        ),
    )


@router.get("/invite/{token}", response_class=HTMLResponse)
def invite_accept_page(token: str, request: Request):
    details = None
    invite_error = None
    try:
        details = auth_service.get_invite_details(token)
        if not details:
            invite_error = "This invitation link is invalid or was not found."
        elif details.get("is_consumed"):
            invite_error = "This invitation has already been accepted. You can sign in directly."
        elif details.get("is_expired"):
            invite_error = "This invitation link has expired. Please request a new invite from your workspace admin."
    except Exception as exc:
        invite_error = str(exc)

    return templates.TemplateResponse(
        request=request,
        name="public_invite.html",
        context=_base_ctx(
            request,
            extra={
                "invite_token": token,
                "invite": details,
                "invite_error": invite_error,
            },
        ),
    )


@router.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_reset_password.html",
        context=_base_ctx(request, extra={"reset_mode": "request", "reset_token": ""}),
    )


@router.get("/reset-password/{token}", response_class=HTMLResponse)
def reset_password_token_page(token: str, request: Request):
    details = None
    token_error = None
    try:
        details = auth_service.get_reset_details(token)
        if not details or details.get("is_consumed") or details.get("is_expired"):
            token_error = "This password reset link is invalid or has expired."
    except Exception as exc:
        token_error = str(exc)
    return templates.TemplateResponse(
        request=request,
        name="public_reset_password.html",
        context=_base_ctx(
            request,
            extra={
                "reset_mode": "consume",
                "reset_token": token,
                "reset_details": details,
                "token_error": token_error,
            },
        ),
    )


# -------------------- Public JSON APIs --------------------


@router.get("/api/public/check-slug")
def api_check_slug(slug: str = Query(default="")):
    try:
        return auth_service.check_slug_availability(slug)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/public/auth/login")
async def api_universal_login(request: Request):
    data = await request.json()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    workspace_slug = (data.get("workspace") or "").strip().lower() or None

    try:
        result = await run_in_threadpool(
            auth_service.authenticate_universal,
            email,
            password,
            workspace_slug,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        raise HTTPException(status_code=503, detail="Authentication database is temporarily unreachable.")

    if result["mode"] == "select_workspace":
        return {
            "ok": True,
            "mode": "select_workspace",
            "workspaces": [
                {
                    "slug": w["slug"],
                    "business_name": w["business_name"],
                    "industry_name": w["industry_name"],
                    "logo_url": w.get("logo_url"),
                    "role_code": w["role_code"],
                }
                for w in result["workspaces"]
            ],
        }

    chosen = result["workspace"]
    _set_workspace_session(request, chosen, result.get("workspaces") or [chosen])
    return {
        "ok": True,
        "mode": "authenticated",
        "slug": chosen["slug"],
        "business_name": chosen["business_name"],
        "redirect": app_url(request, f"/t/{chosen['slug']}/"),
    }


@router.post("/api/public/auth/switch-workspace")
async def api_switch_workspace(request: Request):
    data = await request.json()
    target_slug = (data.get("slug") or "").strip().lower()
    current_slug = request.session.get("tenant_slug")
    current_uid = request.session.get("tenant_user_id")
    if not current_slug or not current_uid:
        raise HTTPException(status_code=401, detail="Authentication required.")

    current_tenant = tenant_service.get_tenant_by_slug(current_slug)
    current_user = tenant_service.get_user(current_tenant, current_uid) if current_tenant else None
    email = (
        request.session.get("user_email")
        or (current_user.get("email") if current_user else "")
        or ""
    ).strip().lower()
    if not email:
        raise HTTPException(status_code=401, detail="Unable to verify workspace identity.")

    memberships = auth_service.get_memberships_for_email(email)
    match = next((m for m in memberships if m["slug"] == target_slug), None)
    if not match:
        raise HTTPException(status_code=403, detail="You do not have active access to that workspace.")

    target_tenant = tenant_service.get_tenant_by_slug(target_slug)
    target_user = tenant_service.get_user(target_tenant, match["tenant_user_id"]) if target_tenant else None
    if not target_user or target_user.get("status") != "ACTIVE":
        raise HTTPException(status_code=403, detail="Workspace user account is not active.")

    request.session["tenant_slug"] = target_slug
    request.session["tenant_user_id"] = str(target_user["id"])
    request.session["user_email"] = email
    request.session["available_workspaces"] = [
        {
            "slug": m["slug"],
            "business_name": m["business_name"],
            "role_code": m["role_code"],
            "logo_url": m.get("logo_url"),
        }
        for m in memberships
    ]
    return {
        "ok": True,
        "slug": target_slug,
        "redirect": app_url(request, f"/t/{target_slug}/"),
    }


@router.post("/api/public/auth/signup")
async def api_company_signup(request: Request):
    data = await request.json()
    ip_addr = request.client.host if request.client else None
    try:
        result = await run_in_threadpool(
            auth_service.register_company_signup,
            data,
            ip_addr,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        raise HTTPException(status_code=503, detail="Workspace provisioning database is temporarily unreachable.")

    tenant = result["tenant"]
    if result["status"] == "PROVISIONED" and result.get("user"):
        ws_obj = {
            "slug": tenant["slug"],
            "business_name": tenant["business_name"],
            "role_code": "OWNER",
            "user_id": str(result["user"]["id"]),
            "user_email": (data.get("owner_email") or "").strip().lower(),
            "logo_url": tenant.get("logo_url"),
        }
        _set_workspace_session(request, ws_obj, result.get("workspaces") or [ws_obj])
        return {
            "ok": True,
            "status": "PROVISIONED",
            "slug": tenant["slug"],
            "business_name": tenant["business_name"],
            "redirect": app_url(request, f"/t/{tenant['slug']}/?welcome=1"),
        }

    return {
        "ok": True,
        "status": "PENDING_ONBOARDING",
        "slug": tenant["slug"],
        "business_name": tenant["business_name"],
        "message": (
            f"Thank you! {tenant['business_name']} (/t/{tenant['slug']}) has been reserved. "
            "Our UAE onboarding team will activate your workspace shortly."
        ),
    }


@router.post("/api/public/auth/accept-invite")
async def api_accept_invite(request: Request):
    data = await request.json()
    token = (data.get("token") or "").strip()
    full_name = (data.get("full_name") or "").strip()
    password = data.get("password") or ""
    try:
        result = await run_in_threadpool(
            auth_service.accept_team_invite,
            token,
            full_name,
            password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    tenant = result["tenant"]
    user = result["user"]
    ws_obj = {
        "slug": tenant["slug"],
        "business_name": tenant["business_name"],
        "role_code": user.get("role_code") or "AGENT",
        "user_id": str(user["id"]),
        "user_email": user.get("email") or "",
        "logo_url": tenant.get("logo_url"),
    }
    _set_workspace_session(request, ws_obj, result.get("workspaces") or [ws_obj])
    return {
        "ok": True,
        "slug": tenant["slug"],
        "redirect": app_url(request, f"/t/{tenant['slug']}/"),
    }


@router.post("/api/public/auth/forgot-password")
async def api_forgot_password(request: Request):
    data = await request.json()
    base = marketing_url(request, "/").rstrip("/")
    if base == "":
        base = f"{request.url.scheme}://{request.headers.get('host', '127.0.0.1:8000')}"
    try:
        res = await run_in_threadpool(
            auth_service.create_password_reset,
            data.get("email") or "",
            data.get("workspace") or None,
            base,
        )
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/public/auth/reset-password")
async def api_reset_password(request: Request):
    data = await request.json()
    try:
        res = await run_in_threadpool(
            auth_service.consume_password_reset,
            data.get("token") or "",
            data.get("password") or "",
        )
        return {
            **res,
            "login_url": marketing_url(request, f"/login?workspace={res['slug']}"),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/api/public/workspace-preview")
def api_workspace_preview(slug: str = Query(default="")):
    clean = (slug or "").strip().lower()
    if not clean:
        raise HTTPException(status_code=404, detail="Workspace not found")
    try:
        t = tenant_service.get_tenant_by_slug(clean)
    except Exception:
        raise HTTPException(status_code=503, detail="Database temporarily unreachable.")
    if not t:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return {
        "slug": t.get("slug"),
        "business_name": t.get("business_name"),
        "industry_name": t.get("industry_name") or "WORKSPACE",
        "logo_url": t.get("logo_url"),
    }


@router.post("/api/public/enquiries")
async def api_create_enquiry(request: Request):
    data = await request.json()
    ip_addr = request.client.host if request.client else None
    try:
        saved = await run_in_threadpool(auth_service.create_public_enquiry, data, ip_addr)
        return JSONResponse(jsonable_encoder({"ok": True, "enquiry": saved}))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        raise HTTPException(status_code=503, detail="Enquiry database is temporarily unreachable.")
