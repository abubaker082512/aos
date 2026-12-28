"""Universal multi-company login, self-serve company signup, team invites & public enquiries."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import secrets
import smtplib
from email.message import EmailMessage
from typing import Any

from backend.core.config import ROOT, settings
from backend.core.db import master_conn
from backend.core.security import hash_password
from backend.platform import service as platform_service
from backend.tenant import access_service, service as tenant_service

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

RESERVED_SLUGS = {
    "login",
    "signup",
    "logout",
    "register",
    "invite",
    "invites",
    "forgot-password",
    "reset-password",
    "pricing",
    "features",
    "security",
    "industries",
    "terms",
    "privacy",
    "refund-policy",
    "platform",
    "admin",
    "superadmin",
    "api",
    "static",
    "media",
    "health",
    "app",
    "www",
    "mail",
    "smtp",
    "webhooks",
    "voice",
    "t",
    "nextio",
    "agentos",
    "workspace",
    "dashboard",
    "support",
    "billing",
    "docs",
}

_SCHEMA_ENSURED = False


def ensure_phase4_schema() -> None:
    """Idempotently ensure Phase 4 public SaaS tables exist in Master DB."""
    global _SCHEMA_ENSURED
    if _SCHEMA_ENSURED:
        return
    sql_path = ROOT / "database" / "master" / "phase4_public_saas.sql"
    if not sql_path.exists():
        return
    with master_conn() as conn:
        conn.execute(sql_path.read_text(encoding="utf-8"))
    _SCHEMA_ENSURED = True


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256((raw_token or "").encode("utf-8")).hexdigest()


def _send_optional_email(to_email: str, subject: str, body_text: str) -> bool:
    if not settings.smtp_host or not settings.smtp_from_email or not to_email:
        return False
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = settings.smtp_from_email
        msg["To"] = to_email
        msg.set_content(body_text)
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            smtp.ehlo()
            if settings.smtp_port in {587, 25}:
                try:
                    smtp.starttls()
                except Exception:
                    pass
            if settings.smtp_user and settings.smtp_password:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        return True
    except Exception:
        return False


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")
    return cleaned[:48]


def check_slug_availability(raw_slug: str) -> dict[str, Any]:
    clean = (raw_slug or "").strip().lower()
    if not clean or len(clean) < 2:
        return {
            "slug": clean,
            "available": False,
            "reason": "Workspace slug must be at least 2 characters.",
        }
    if len(clean) > 48 or not SLUG_RE.match(clean):
        return {
            "slug": clean,
            "available": False,
            "reason": "Use lowercase letters, numbers, and hyphens only.",
        }
    if clean in RESERVED_SLUGS:
        return {
            "slug": clean,
            "available": False,
            "reason": "This workspace URL is reserved by AgentOS.",
        }
    try:
        ensure_phase4_schema()
        with master_conn() as conn:
            exists = conn.execute(
                "SELECT 1 FROM platform_tenants WHERE slug = %s LIMIT 1",
                (clean,),
            ).fetchone()
    except Exception:
        return {
            "slug": clean,
            "available": True,
            "reason": "Format valid (live DB check on submit).",
        }
    if exists:
        return {
            "slug": clean,
            "available": False,
            "reason": "This workspace URL is already taken.",
        }
    return {
        "slug": clean,
        "available": True,
        "reason": "Workspace URL is available.",
    }


def upsert_directory_entry(
    tenant_id: str,
    tenant_user_id: str,
    email: str,
    full_name: str | None = None,
    role_code: str = "AGENT",
    status: str = "ACTIVE",
) -> None:
    clean_email = (email or "").strip().lower()
    if not clean_email or not tenant_id or not tenant_user_id:
        return
    ensure_phase4_schema()
    with master_conn() as conn:
        conn.execute(
            """
            INSERT INTO platform_user_directory(
                email_lower, tenant_id, tenant_user_id, full_name, role_code, status, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (email_lower, tenant_id) DO UPDATE SET
                tenant_user_id = EXCLUDED.tenant_user_id,
                full_name = COALESCE(EXCLUDED.full_name, platform_user_directory.full_name),
                role_code = EXCLUDED.role_code,
                status = EXCLUDED.status,
                updated_at = NOW()
            """,
            (
                clean_email,
                str(tenant_id),
                str(tenant_user_id),
                (full_name or "").strip() or None,
                str(role_code or "AGENT").upper(),
                str(status or "ACTIVE").upper(),
            ),
        )


def sync_tenant_directory(tenant: dict[str, Any]) -> int:
    """Sync all users from an isolated tenant DB into Master platform_user_directory."""
    ensure_phase4_schema()
    count = 0
    with tenant_service.tenant_conn(tenant) as tconn:
        rows = tconn.execute(
            """
            SELECT u.id, u.full_name, u.email, u.status,
                   COALESCE(r.code, u.role, 'AGENT') AS role_code
            FROM tenant_users u
            LEFT JOIN roles r ON r.id = u.role_id
            """
        ).fetchall()
    for row in rows:
        upsert_directory_entry(
            tenant_id=str(tenant["id"]),
            tenant_user_id=str(row["id"]),
            email=str(row.get("email") or ""),
            full_name=row.get("full_name"),
            role_code=str(row.get("role_code") or "AGENT"),
            status=str(row.get("status") or "ACTIVE"),
        )
        count += 1
    return count


def list_candidate_workspaces_for_email(email: str) -> list[dict[str, Any]]:
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return []
    ensure_phase4_schema()
    with master_conn() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT ON (t.id)
                t.id, t.slug, t.business_name, t.industry_code,
                i.display_name AS industry_name,
                t.logo_url,
                COALESCE(d.role_code, 'OWNER') AS directory_role
            FROM platform_tenants t
            JOIN industry_catalog i ON i.code = t.industry_code
            LEFT JOIN platform_user_directory d
                ON d.tenant_id = t.id AND d.email_lower = %s AND d.status = 'ACTIVE'
            WHERE t.status = 'ACTIVE'
              AND t.database_status = 'READY'
              AND (d.id IS NOT NULL OR LOWER(t.owner_email) = %s)
            ORDER BY t.id, d.updated_at DESC NULLS LAST
            """,
            (clean_email, clean_email),
        ).fetchall()
    return [dict(r) for r in rows]


def get_memberships_for_email(email: str) -> list[dict[str, Any]]:
    """Return active workspace summaries for the sidebar workspace switcher."""
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return []
    ensure_phase4_schema()
    with master_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                t.slug, t.business_name, t.logo_url,
                i.display_name AS industry_name,
                d.role_code, d.tenant_user_id
            FROM platform_user_directory d
            JOIN platform_tenants t ON t.id = d.tenant_id
            JOIN industry_catalog i ON i.code = t.industry_code
            WHERE d.email_lower = %s
              AND d.status = 'ACTIVE'
              AND t.status = 'ACTIVE'
              AND t.database_status = 'READY'
            ORDER BY t.business_name ASC
            """,
            (clean_email,),
        ).fetchall()
    return [
        {
            "slug": r["slug"],
            "business_name": r["business_name"],
            "logo_url": r.get("logo_url"),
            "industry_name": r["industry_name"],
            "role_code": r["role_code"],
            "tenant_user_id": str(r["tenant_user_id"]),
        }
        for r in rows
    ]


def authenticate_universal(
    email: str,
    password: str,
    target_slug: str | None = None,
) -> dict[str, Any]:
    clean_email = (email or "").strip().lower()
    clean_slug = (target_slug or "").strip().lower() or None
    if not clean_email or not password:
        raise ValueError("Email and password are required.")

    if clean_slug:
        tenant = tenant_service.get_tenant_by_slug(clean_slug)
        tenant = tenant_service.ensure_workspace_ready(tenant)
        user = tenant_service.authenticate_user(tenant, clean_email, password)
        if not user:
            raise PermissionError("Invalid email or password for this workspace.")
        full_user = tenant_service.get_user(tenant, str(user["id"])) or user
        upsert_directory_entry(
            tenant_id=str(tenant["id"]),
            tenant_user_id=str(user["id"]),
            email=clean_email,
            full_name=full_user.get("full_name"),
            role_code=str(full_user.get("role_code") or full_user.get("role") or "AGENT"),
            status="ACTIVE",
        )
        memberships = get_memberships_for_email(clean_email)
        return {
            "mode": "authenticated",
            "workspace": {
                "slug": tenant["slug"],
                "business_name": tenant["business_name"],
                "industry_name": tenant["industry_name"],
                "logo_url": tenant.get("logo_url"),
                "role_code": str(full_user.get("role_code") or full_user.get("role") or "AGENT"),
                "user_id": str(user["id"]),
                "user_email": clean_email,
                "user_name": full_user.get("full_name"),
            },
            "workspaces": memberships,
        }

    candidates = list_candidate_workspaces_for_email(clean_email)
    verified: list[dict[str, Any]] = []
    for cand in candidates:
        t_full = tenant_service.get_tenant_by_slug(cand["slug"])
        if not t_full:
            continue
        try:
            u = tenant_service.authenticate_user(t_full, clean_email, password)
        except Exception:
            continue
        if not u:
            continue
        full_u = tenant_service.get_user(t_full, str(u["id"])) or u
        role_code = str(full_u.get("role_code") or full_u.get("role") or "AGENT").upper()
        upsert_directory_entry(
            tenant_id=str(t_full["id"]),
            tenant_user_id=str(u["id"]),
            email=clean_email,
            full_name=full_u.get("full_name"),
            role_code=role_code,
            status="ACTIVE",
        )
        verified.append(
            {
                "slug": t_full["slug"],
                "business_name": t_full["business_name"],
                "industry_name": t_full["industry_name"],
                "logo_url": t_full.get("logo_url"),
                "role_code": role_code,
                "user_id": str(u["id"]),
                "user_email": clean_email,
                "user_name": full_u.get("full_name"),
            }
        )

    if not verified:
        raise PermissionError("Invalid email or password.")

    if len(verified) == 1:
        return {
            "mode": "authenticated",
            "workspace": verified[0],
            "workspaces": verified,
        }

    return {
        "mode": "select_workspace",
        "workspaces": verified,
    }


def effective_signup_mode() -> str:
    try:
        cfg = platform_service.get_platform_settings().get("settings") or {}
        mode = str(cfg.get("self_serve_signup_mode") or "").strip().lower()
        if mode in {"instant", "approval"}:
            return mode
    except Exception:
        pass
    return "approval" if settings.self_serve_signup_mode == "approval" else "instant"


def register_company_signup(data: dict[str, Any], ip_address: str | None = None) -> dict[str, Any]:
    ensure_phase4_schema()
    business_name = str(data.get("business_name") or "").strip()[:200]
    raw_slug = str(data.get("slug") or "").strip().lower() or slugify(business_name)
    industry_code = str(data.get("industry_code") or "real_estate").strip().lower()
    owner_name = str(data.get("owner_name") or "").strip()[:160]
    owner_email = str(data.get("owner_email") or "").strip().lower()[:255]
    owner_phone = str(data.get("owner_phone") or "").strip()[:60] or None
    password = str(data.get("password") or "")
    plan_code = str(data.get("plan_code") or "trial").strip().lower()
    country = str(data.get("country") or "UAE").strip()[:100]
    city = str(data.get("city") or "Dubai").strip()[:100]

    if not business_name:
        raise ValueError("Company name is required.")
    if not owner_name:
        raise ValueError("Your full name is required.")
    if not owner_email or not EMAIL_RE.match(owner_email):
        raise ValueError("A valid work email is required.")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if industry_code not in {"real_estate", "medical", "general"}:
        industry_code = "general"
    if plan_code not in {"trial", "starter", "growth", "enterprise"}:
        plan_code = "trial"

    slug_check = check_slug_availability(raw_slug)
    if not slug_check["available"]:
        raise ValueError(slug_check["reason"])
    clean_slug = slug_check["slug"]

    # Per-IP rate limit to protect PostgreSQL database provisioning
    if ip_address and ip_address not in {"127.0.0.1", "localhost", "testclient"}:
        with master_conn() as conn:
            recent = conn.execute(
                """
                SELECT COUNT(*)::int AS cnt
                FROM platform_audit_logs
                WHERE action = 'SELF_SERVE_SIGNUP'
                  AND ip_address = %s
                  AND created_at >= NOW() - INTERVAL '1 hour'
                """,
                (ip_address,),
            ).fetchone()
            if recent and int(recent["cnt"] or 0) >= settings.signup_rate_limit_per_hour:
                raise ValueError("Too many workspace signups from this network. Please try again later or contact support.")

    tenant_payload = {
        "slug": clean_slug,
        "business_name": business_name,
        "industry_code": industry_code,
        "owner_name": owner_name,
        "owner_email": owner_email,
        "owner_phone": owner_phone,
        "company_email": owner_email,
        "company_phone": owner_phone,
        "country": country,
        "city": city,
        "timezone": "Asia/Dubai",
        "plan_code": "trial" if plan_code == "enterprise" else plan_code,
        "notes": f"Self-serve signup (requested plan: {plan_code})",
    }

    created = platform_service.create_tenant(tenant_payload, admin_id=None)
    with master_conn() as conn:
        conn.execute(
            "UPDATE platform_tenants SET signup_source='SELF_SERVE' WHERE id=%s",
            (created["id"],),
        )
    platform_service.audit(
        None,
        "SELF_SERVE_SIGNUP",
        "tenant",
        created["id"],
        {"slug": clean_slug, "industry": industry_code, "plan_requested": plan_code},
        ip=ip_address,
    )

    mode = effective_signup_mode()
    should_provision_now = (
        mode == "instant"
        and settings.tenant_db_provisioning
        and industry_code in {"real_estate", "general"}
        and plan_code != "enterprise"
    )

    if should_provision_now:
        provisioned = platform_service.provision_tenant(
            created["id"],
            admin_id=None,
            owner_password=password,
        )
        t_full = tenant_service.get_tenant_by_slug(clean_slug)
        owner_user = tenant_service.authenticate_user(t_full, owner_email, password)
        if owner_user:
            upsert_directory_entry(
                tenant_id=str(provisioned["id"]),
                tenant_user_id=str(owner_user["id"]),
                email=owner_email,
                full_name=owner_name,
                role_code="OWNER",
                status="ACTIVE",
            )
        return {
            "status": "PROVISIONED",
            "tenant": provisioned,
            "user": owner_user,
            "workspaces": get_memberships_for_email(owner_email),
        }

    # Guided / Early Access or Manual Approval Queue
    create_public_enquiry(
        {
            "enquiry_type": "access",
            "full_name": owner_name,
            "email": owner_email,
            "company_name": business_name,
            "industry": industry_code,
            "phone": owner_phone or "",
            "interest": f"Workspace signup ({clean_slug} · {plan_code})",
            "message": "Queued for guided onboarding / approval from /signup.",
        },
        ip_address=ip_address,
    )
    return {
        "status": "PENDING_ONBOARDING",
        "tenant": created,
        "user": None,
        "workspaces": [],
    }


def create_team_invite(
    tenant: dict[str, Any],
    actor_user_id: str,
    data: dict[str, Any],
    invite_base_url: str = "",
) -> dict[str, Any]:
    ensure_phase4_schema()
    full_name = str(data.get("full_name") or "").strip()[:160]
    email = str(data.get("email") or "").strip().lower()[:255]
    role_id = data.get("role_id")

    if not full_name:
        raise ValueError("Full name is required.")
    if not email or not EMAIL_RE.match(email):
        raise ValueError("A valid email address is required.")
    if not role_id:
        raise ValueError("Role selection is required.")

    quota = access_service.access_summary(tenant)
    if quota.get("remaining") is not None and int(quota["remaining"]) <= 0:
        raise ValueError(
            f"Seat limit reached ({quota['user_limit']} active users). Upgrade your plan to invite more members."
        )

    with tenant_service.tenant_conn(tenant) as tconn:
        role = tconn.execute(
            "SELECT id, code, name, status FROM roles WHERE id = %s LIMIT 1",
            (role_id,),
        ).fetchone()
        if not role or role["status"] != "ACTIVE":
            raise ValueError("Selected role is not active.")
        if role["code"] == "OWNER":
            raise ValueError("Owner role cannot be assigned via team invites.")
        existing_user = tconn.execute(
            "SELECT 1 FROM tenant_users WHERE LOWER(email) = %s LIMIT 1",
            (email,),
        ).fetchone()
        if existing_user:
            raise ValueError("A user with this email already exists in your workspace.")

    raw_token = f"inv_{secrets.token_urlsafe(24)}"
    token_hash = _hash_token(raw_token)
    expires_at = datetime.now(timezone.utc) + timedelta(days=7)

    with master_conn() as conn:
        conn.execute(
            """
            INSERT INTO platform_auth_tokens(
                token_hash, token_type, tenant_id, email_lower, full_name,
                role_code, invited_by_user_id, expires_at
            )
            VALUES (%s, 'TEAM_INVITE', %s, %s, %s, %s, %s, %s)
            """,
            (
                token_hash,
                tenant["id"],
                email,
                full_name,
                role["code"],
                actor_user_id,
                expires_at,
            ),
        )

    invite_url = f"{invite_base_url.rstrip('/')}/invite/{raw_token}" if invite_base_url else f"/invite/{raw_token}"
    email_sent = _send_optional_email(
        to_email=email,
        subject=f"You're invited to join {tenant['business_name']} on AgentOS",
        body_text=(
            f"Hello {full_name},\n\n"
            f"You have been invited to join {tenant['business_name']} ({role['name']}) on AgentOS by Nextio.\n"
            f"Activate your account here (expires in 7 days):\n{invite_url}\n"
        ),
    )

    return {
        "ok": True,
        "invite_url": invite_url,
        "token": raw_token,
        "email": email,
        "full_name": full_name,
        "role_code": role["code"],
        "role_name": role["name"],
        "expires_at": expires_at.isoformat(),
        "email_sent": email_sent,
    }


def get_invite_details(raw_token: str) -> dict[str, Any] | None:
    ensure_phase4_schema()
    token_hash = _hash_token((raw_token or "").strip())
    with master_conn() as conn:
        row = conn.execute(
            """
            SELECT a.*, t.slug, t.business_name, t.logo_url, t.status AS tenant_status,
                   t.database_status
            FROM platform_auth_tokens a
            JOIN platform_tenants t ON t.id = a.tenant_id
            WHERE a.token_hash = %s AND a.token_type = 'TEAM_INVITE'
            LIMIT 1
            """,
            (token_hash,),
        ).fetchone()
    if not row:
        return None
    out = dict(row)
    now = datetime.now(timezone.utc)
    out["is_expired"] = bool(out.get("expires_at") and out["expires_at"] < now)
    out["is_consumed"] = out.get("consumed_at") is not None
    return out


def accept_team_invite(raw_token: str, full_name: str, password: str) -> dict[str, Any]:
    details = get_invite_details(raw_token)
    if not details:
        raise ValueError("This invitation link is invalid.")
    if details["is_consumed"]:
        raise ValueError("This invitation has already been accepted. Please sign in at /login.")
    if details["is_expired"]:
        raise ValueError("This invitation link has expired. Ask your workspace admin for a new link.")
    if len(password or "") < 8:
        raise ValueError("Password must be at least 8 characters.")

    tenant = tenant_service.get_tenant_by_slug(details["slug"])
    tenant = tenant_service.ensure_workspace_ready(tenant)

    clean_name = (full_name or details.get("full_name") or "").strip()[:160]
    if not clean_name:
        raise ValueError("Full name is required.")

    with tenant_service.tenant_conn(tenant) as tconn:
        role = tconn.execute(
            "SELECT id, code, name FROM roles WHERE code = %s AND status = 'ACTIVE' LIMIT 1",
            (details["role_code"],),
        ).fetchone()
        if not role:
            role = tconn.execute(
                "SELECT id, code, name FROM roles WHERE code != 'OWNER' AND status = 'ACTIVE' ORDER BY is_system DESC LIMIT 1"
            ).fetchone()
        if not role:
            raise ValueError("Workspace role is no longer available.")

    actor_id = str(details.get("invited_by_user_id") or "")
    if not actor_id:
        with tenant_service.tenant_conn(tenant) as tconn:
            owner_row = tconn.execute(
                "SELECT id FROM tenant_users WHERE role='OWNER' LIMIT 1"
            ).fetchone()
            actor_id = str(owner_row["id"]) if owner_row else ""

    created_user = access_service.create_user(
        tenant=tenant,
        actor_user_id=actor_id or None,
        data={
            "full_name": clean_name,
            "email": details["email_lower"],
            "password": password,
            "role_id": str(role["id"]),
            "status": "ACTIVE",
        },
    )

    with master_conn() as conn:
        conn.execute(
            "UPDATE platform_auth_tokens SET consumed_at = NOW() WHERE id = %s",
            (details["id"],),
        )

    upsert_directory_entry(
        tenant_id=str(tenant["id"]),
        tenant_user_id=str(created_user["id"]),
        email=details["email_lower"],
        full_name=clean_name,
        role_code=str(created_user.get("role_code") or role["code"]),
        status="ACTIVE",
    )

    return {
        "tenant": tenant,
        "user": created_user,
        "workspaces": get_memberships_for_email(details["email_lower"]),
    }


def create_password_reset(email: str, slug: str | None = None, base_url: str = "") -> dict[str, Any]:
    ensure_phase4_schema()
    clean_email = (email or "").strip().lower()
    if not clean_email or not EMAIL_RE.match(clean_email):
        raise ValueError("Please enter a valid work email address.")

    candidates = list_candidate_workspaces_for_email(clean_email)
    if slug:
        candidates = [c for c in candidates if c["slug"] == slug.strip().lower()]

    if not candidates:
        # Avoid leaking whether an email exists
        return {"ok": True, "sent": False}

    target = candidates[0]
    raw_token = f"rst_{secrets.token_urlsafe(24)}"
    token_hash = _hash_token(raw_token)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)

    with master_conn() as conn:
        conn.execute(
            """
            INSERT INTO platform_auth_tokens(
                token_hash, token_type, tenant_id, email_lower, expires_at
            )
            VALUES (%s, 'PASSWORD_RESET', %s, %s, %s)
            """,
            (token_hash, target["id"], clean_email, expires_at),
        )

    reset_url = f"{base_url.rstrip('/')}/reset-password/{raw_token}" if base_url else f"/reset-password/{raw_token}"
    sent = _send_optional_email(
        to_email=clean_email,
        subject="Reset your AgentOS password",
        body_text=(
            f"A password reset was requested for your AgentOS workspace ({target['business_name']}).\n"
            f"Reset link (valid for 60 minutes):\n{reset_url}\n"
        ),
    )
    res: dict[str, Any] = {"ok": True, "sent": sent}
    if settings.env != "production" and not sent:
        res["dev_reset_url"] = reset_url
    return res


def get_reset_details(raw_token: str) -> dict[str, Any] | None:
    ensure_phase4_schema()
    token_hash = _hash_token((raw_token or "").strip())
    with master_conn() as conn:
        row = conn.execute(
            """
            SELECT a.*, t.slug, t.business_name
            FROM platform_auth_tokens a
            JOIN platform_tenants t ON t.id = a.tenant_id
            WHERE a.token_hash = %s AND a.token_type = 'PASSWORD_RESET'
            LIMIT 1
            """,
            (token_hash,),
        ).fetchone()
    if not row:
        return None
    out = dict(row)
    now = datetime.now(timezone.utc)
    out["is_expired"] = bool(out.get("expires_at") and out["expires_at"] < now)
    out["is_consumed"] = out.get("consumed_at") is not None
    return out


def consume_password_reset(raw_token: str, new_password: str) -> dict[str, Any]:
    details = get_reset_details(raw_token)
    if not details or details["is_consumed"] or details["is_expired"]:
        raise ValueError("This password reset link is invalid or has expired.")
    if len(new_password or "") < 8:
        raise ValueError("New password must be at least 8 characters.")

    clean_email = details["email_lower"]
    pw_hash = hash_password(new_password)

    # Update password across every active workspace where this email belongs so login stays consistent
    candidates = list_candidate_workspaces_for_email(clean_email)
    updated_any = False
    for cand in candidates:
        t_full = tenant_service.get_tenant_by_slug(cand["slug"])
        if not t_full:
            continue
        try:
            with tenant_service.tenant_conn(t_full) as tconn:
                row = tconn.execute(
                    """
                    UPDATE tenant_users
                    SET password_hash = %s, updated_at = NOW()
                    WHERE LOWER(email) = %s AND status = 'ACTIVE'
                    RETURNING id
                    """,
                    (pw_hash, clean_email),
                ).fetchone()
                if row:
                    updated_any = True
        except Exception:
            continue

    if not updated_any:
        raise ValueError("Active user account could not be found.")

    with master_conn() as conn:
        conn.execute(
            "UPDATE platform_auth_tokens SET consumed_at = NOW() WHERE id = %s",
            (details["id"],),
        )
    return {"ok": True, "slug": details["slug"]}


def create_public_enquiry(data: dict[str, Any], ip_address: str | None = None) -> dict[str, Any]:
    ensure_phase4_schema()
    enquiry_type = str(data.get("enquiry_type") or "demo").strip().lower()[:40]
    if enquiry_type not in {"access", "demo", "business", "investor", "early_bird"}:
        enquiry_type = "demo"
    full_name = str(data.get("full_name") or data.get("name") or "").strip()[:160]
    email = str(data.get("email") or "").strip().lower()[:255]
    company_name = str(data.get("company_name") or data.get("company") or "").strip()[:200] or None
    industry = str(data.get("industry") or "").strip()[:100] or None
    phone = str(data.get("phone") or "").strip()[:60] or None
    interest = str(data.get("interest") or "").strip()[:160] or None
    message = str(data.get("message") or "").strip()[:2000] or None

    if not full_name:
        raise ValueError("Name is required.")
    if not email or not EMAIL_RE.match(email):
        raise ValueError("Valid work email is required.")

    with master_conn() as conn:
        row = conn.execute(
            """
            INSERT INTO platform_public_enquiries(
                enquiry_type, full_name, email, company_name, industry,
                phone, interest, message, ip_address
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id, enquiry_type, full_name, email, company_name, created_at
            """,
            (
                enquiry_type,
                full_name,
                email,
                company_name,
                industry,
                phone,
                interest,
                message,
                ip_address,
            ),
        ).fetchone()

    _send_optional_email(
        to_email=settings.smtp_from_email,
        subject=f"[AgentOS Website] New {enquiry_type.upper()} enquiry from {full_name}",
        body_text=json.dumps(
            {
                "type": enquiry_type,
                "name": full_name,
                "email": email,
                "company": company_name,
                "industry": industry,
                "phone": phone,
                "interest": interest,
                "message": message,
            },
            indent=2,
        ),
    )

    return dict(row)


def list_public_enquiries(limit: int = 50) -> list[dict[str, Any]]:
    ensure_phase4_schema()
    with master_conn() as conn:
        rows = conn.execute(
            """
            SELECT *
            FROM platform_public_enquiries
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (min(max(limit, 1), 200),),
        ).fetchall()
    return [dict(r) for r in rows]
