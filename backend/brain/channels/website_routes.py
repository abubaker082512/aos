from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from fastapi.encoders import jsonable_encoder
from starlette.concurrency import run_in_threadpool

from backend.brain.channels import website


router = APIRouter(
    tags=["Website Brain"],
)


def _session_token(
    request: Request,
    data: dict | None = None,
) -> str:
    """
    Prefer header for deployment.
    JSON fallback is useful for simple testing clients.
    """
    header_token = (
        request.headers.get(
            "X-AgentOS-Session-Token"
        )
        or ""
    ).strip()

    if header_token:
        return header_token

    if isinstance(
        data,
        dict,
    ):
        return str(
            data.get(
                "session_token"
            )
            or ""
        ).strip()

    return ""


@router.post(
    "/t/{slug}/api/website-brain/session"
)
async def create_website_session(
    slug: str,
    request: Request,
):
    tenant = website.resolve_tenant(
        slug
    )

    data = await request.json()

    try:
        result = website.create_session(
            tenant,
            visitor_id=(
                data.get(
                    "visitor_id"
                )
                or None
            ),
            initial_identity=(
                data.get(
                    "identity"
                )
                if isinstance(
                    data.get(
                        "identity"
                    ),
                    dict,
                )
                else None
            ),
        )

        return jsonable_encoder(
            result
        )

    except website.WebsiteSessionError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(
                exc
            ),
        )


@router.post(
    "/t/{slug}/api/website-brain/{session_id}/message"
)
async def website_message(
    slug: str,
    session_id: str,
    request: Request,
):
    tenant = website.resolve_tenant(
        slug
    )

    data = await request.json()

    try:
        result = await run_in_threadpool(
            website.add_customer_message,
            tenant,
            session_id=session_id,
            public_token=_session_token(
                request,
                data,
            ),
            message=(
                data.get(
                    "message"
                )
                or ""
            ),
        )

        return jsonable_encoder(
            result
        )

    except website.WebsiteSessionError as exc:
        message = str(
            exc
        )

        status_code = (
            401
            if "token" in message.lower()
            else 400
        )

        raise HTTPException(
            status_code=status_code,
            detail=message,
        )


@router.get(
    "/t/{slug}/api/website-brain/{session_id}"
)
def website_session(
    slug: str,
    session_id: str,
    request: Request,
    limit: int = 50,
):
    tenant = website.resolve_tenant(
        slug
    )

    try:
        result = website.get_session(
            tenant,
            session_id=session_id,
            public_token=_session_token(
                request
            ),
            message_limit=limit,
        )

        return jsonable_encoder(
            result
        )

    except website.WebsiteSessionError as exc:
        message = str(
            exc
        )

        status_code = (
            401
            if "token" in message.lower()
            else 400
        )

        raise HTTPException(
            status_code=status_code,
            detail=message,
        )


@router.get(
    "/t/{slug}/api/website-brain/{session_id}/export"
)
def export_website_session(
    slug: str,
    session_id: str,
    request: Request,
    format: str = "txt",
):
    tenant = website.resolve_tenant(
        slug
    )

    try:
        data = website.export_session(
            tenant,
            session_id=session_id,
            public_token=_session_token(
                request
            ),
        )

        safe_format = str(
            format
            or "txt"
        ).strip().lower()

        business_name = str(
            tenant.get(
                "business_name"
            )
            or tenant.get(
                "name"
            )
            or slug
        )

        if safe_format == "json":
            content = json.dumps(
                data,
                ensure_ascii=False,
                indent=2,
                default=str,
            )

            media_type = (
                "application/json; charset=utf-8"
            )

            extension = "json"

        else:
            content = website.export_session_text(
                data,
                business_name,
            )

            media_type = (
                "text/plain; charset=utf-8"
            )

            extension = "txt"

        filename = (
            f"agentos-{slug}-brain-{session_id}.{extension}"
        )

        return Response(
            content=content,
            media_type=media_type,
            headers={
                "Content-Disposition":
                    f'attachment; filename="{filename}"',
            },
        )

    except website.WebsiteSessionError as exc:
        message = str(
            exc
        )

        status_code = (
            401
            if "token" in message.lower()
            else 400
        )

        raise HTTPException(
            status_code=status_code,
            detail=message,
        )
