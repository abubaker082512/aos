"""Dual-domain host classification and URL builders for agentosbynextio.com & app.agentosbynextio.com."""
from __future__ import annotations

from fastapi import Request
from backend.core.config import settings

LOCAL_HOSTS = {"127.0.0.1", "localhost", "testserver", "0.0.0.0"}


def extract_hostname(request: Request) -> str:
    raw = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.hostname
        or ""
    )
    first = raw.split(",")[0].strip().lower()
    if ":" in first and not first.startswith("["):
        first = first.split(":", 1)[0]
    return first


def request_scheme(request: Request) -> str:
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto in {"http", "https"}:
        return proto
    host = extract_hostname(request)
    if host and host not in LOCAL_HOSTS and settings.public_site_domain in host:
        return "https"
    return request.url.scheme or "http"


def classify_host(request: Request) -> str:
    """Return 'marketing', 'app', or 'local'."""
    host = extract_hostname(request)
    override = (request.query_params.get("domain") or "").strip().lower()
    if host in LOCAL_HOSTS or not host:
        if override in {"marketing", "app"}:
            return override
        return "local"

    if host == settings.app_subdomain or host.startswith("app."):
        return "app"

    if host in {settings.public_site_domain, f"www.{settings.public_site_domain}"}:
        return "marketing"

    return "local"


def is_production_domain_request(request: Request) -> bool:
    host = extract_hostname(request)
    if not host or host in LOCAL_HOSTS:
        return False
    return (
        host == settings.public_site_domain
        or host == f"www.{settings.public_site_domain}"
        or host == settings.app_subdomain
        or host.endswith(f".{settings.public_site_domain}")
    )


def app_url(request: Request, path: str) -> str:
    clean_path = path if path.startswith("/") else f"/{path}"
    if is_production_domain_request(request) or classify_host(request) in {"marketing", "app"}:
        if extract_hostname(request) in LOCAL_HOSTS:
            return clean_path
        scheme = request_scheme(request)
        return f"{scheme}://{settings.app_subdomain}{clean_path}"
    return clean_path


def marketing_url(request: Request, path: str) -> str:
    clean_path = path if path.startswith("/") else f"/{path}"
    if is_production_domain_request(request) or classify_host(request) in {"marketing", "app"}:
        if extract_hostname(request) in LOCAL_HOSTS:
            return clean_path
        scheme = request_scheme(request)
        return f"{scheme}://{settings.public_site_domain}{clean_path}"
    return clean_path
