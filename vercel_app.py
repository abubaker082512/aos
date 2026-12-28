"""Lightweight Vercel serverless FastAPI entrypoint for AgentOS by Nextio (agentosbynextio.com).

Serves the dark cinematic marketing website, SEO blog, legal pages, sitemap/robots,
and universal auth UI directly on Vercel's edge/serverless runtime with zero heavy
PostgreSQL/ML dependencies. Proxies /api/public/* and forwards workspace routes to
your Oracle Cloud backend (configured via APP_BACKEND_URL / APP_SUBDOMAIN).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from backend.website import blog_data

ROOT = Path(__file__).resolve().parent

PUBLIC_SITE_DOMAIN = os.getenv("PUBLIC_SITE_DOMAIN", "agentosbynextio.com").strip().lower()
APP_SUBDOMAIN = os.getenv("APP_SUBDOMAIN", "app.agentosbynextio.com").strip().lower()
APP_BACKEND_URL = os.getenv("APP_BACKEND_URL", f"https://{APP_SUBDOMAIN}").strip().rstrip("/")
SESSION_SECRET = os.getenv("APP_SECRET", "agentos-vercel-public-session-key")
SESSION_COOKIE_DOMAIN = os.getenv("SESSION_COOKIE_DOMAIN", "").strip() or None

app = FastAPI(title="AgentOS by Nextio Website", version="1.0.0-vercel")
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    https_only=os.getenv("VERCEL", "") != "",
    same_site="lax",
    domain=SESSION_COOKIE_DOMAIN,
)

STATIC_DIR = ROOT / "backend" / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

templates = Jinja2Templates(directory=str(ROOT / "backend" / "templates"))


def _marketing_url(path: str) -> str:
    return path if path.startswith("/") else f"/{path}"


def _app_url(path: str) -> str:
    clean = path if path.startswith("/") else f"/{path}"
    base = APP_BACKEND_URL if APP_BACKEND_URL.startswith("http") else f"https://{APP_SUBDOMAIN}"
    return f"{base}{clean}"


def _ctx(request: Request, active_nav: str = "", extra: dict[str, Any] | None = None) -> dict[str, Any]:
    ctx: dict[str, Any] = {
        "request": request,
        "active_nav": active_nav,
        "public_domain": PUBLIC_SITE_DOMAIN,
        "app_domain": APP_SUBDOMAIN,
        "host_mode": "marketing",
        "session_slug": request.session.get("tenant_slug"),
        "app_url": _app_url,
        "marketing_url": _marketing_url,
    }
    if extra:
        ctx.update(extra)
    return ctx


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "agentos-website-vercel",
        "public_domain": PUBLIC_SITE_DOMAIN,
        "app_backend": APP_BACKEND_URL,
    }


# -------------------- Marketing, Blog & Legal Pages --------------------


@app.get("/", response_class=HTMLResponse)
@app.get("/dark", response_class=HTMLResponse)
@app.get("/home-dark", response_class=HTMLResponse)
def home_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_home_dark_v2.html",
        context=_ctx(request, active_nav="home", extra={"latest_posts": blog_data.BLOG_POSTS[:3]}),
    )


@app.get("/light", response_class=HTMLResponse)
def light_archive(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_home.html",
        context=_ctx(request, active_nav="home"),
    )


@app.get("/features", response_class=HTMLResponse)
@app.get("/product", response_class=HTMLResponse)
def features_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_features.html",
        context=_ctx(request, active_nav="features"),
    )


@app.get("/industries", response_class=HTMLResponse)
def industries_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_industries.html",
        context=_ctx(request, active_nav="industries"),
    )


@app.get("/pricing", response_class=HTMLResponse)
def pricing_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_pricing.html",
        context=_ctx(request, active_nav="pricing"),
    )


@app.get("/security", response_class=HTMLResponse)
def security_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_security.html",
        context=_ctx(request, active_nav="security"),
    )


@app.get("/about", response_class=HTMLResponse)
def about_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_about.html",
        context=_ctx(request, active_nav="about"),
    )


@app.get("/contact", response_class=HTMLResponse)
def contact_page(request: Request, type: str = Query(default="demo")):
    enq_type = (type or "demo").strip().lower()
    if enq_type not in {"demo", "access", "business", "investor"}:
        enq_type = "demo"
    return templates.TemplateResponse(
        request=request,
        name="public_contact.html",
        context=_ctx(request, active_nav="contact", extra={"enquiry_type": enq_type}),
    )


@app.get("/blog", response_class=HTMLResponse)
def blog_index_page(request: Request):
    featured = next((p for p in blog_data.BLOG_POSTS if p.get("featured")), blog_data.BLOG_POSTS[0])
    return templates.TemplateResponse(
        request=request,
        name="public_blog.html",
        context=_ctx(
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


@app.get("/blog/category/{category_slug}", response_class=HTMLResponse)
def blog_category_page(category_slug: str, request: Request):
    clean = (category_slug or "all").strip().lower()
    cat_obj = next((c for c in blog_data.BLOG_CATEGORIES if c["slug"] == clean), None)
    if not cat_obj:
        raise HTTPException(status_code=404, detail="Blog category not found")
    filtered = blog_data.BLOG_POSTS if clean == "all" else [
        p for p in blog_data.BLOG_POSTS if p["category_slug"] == clean
    ]
    return templates.TemplateResponse(
        request=request,
        name="public_blog.html",
        context=_ctx(
            request,
            active_nav="blog",
            extra={
                "categories": blog_data.BLOG_CATEGORIES,
                "active_category": clean,
                "active_category_name": cat_obj["name"] if clean != "all" else "",
                "featured_post": None,
                "posts": filtered,
            },
        ),
    )


@app.get("/blog/{slug}", response_class=HTMLResponse)
def blog_post_page(slug: str, request: Request):
    post = blog_data.get_post_by_slug(slug)
    if not post:
        raise HTTPException(status_code=404, detail="Article not found")
    return templates.TemplateResponse(
        request=request,
        name="public_blog_post.html",
        context=_ctx(
            request,
            active_nav="blog",
            extra={
                "post": post,
                "related_posts": blog_data.get_related_posts(post, limit=3),
            },
        ),
    )


@app.get("/terms", response_class=HTMLResponse)
def terms_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_legal.html",
        context=_ctx(request, active_nav="legal", extra={"legal_doc": "terms"}),
    )


@app.get("/privacy", response_class=HTMLResponse)
def privacy_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_legal.html",
        context=_ctx(request, active_nav="legal", extra={"legal_doc": "privacy"}),
    )


@app.get("/refund-policy", response_class=HTMLResponse)
def refund_policy_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_legal.html",
        context=_ctx(request, active_nav="legal", extra={"legal_doc": "refund"}),
    )


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml():
    base = f"https://{PUBLIC_SITE_DOMAIN}"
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
    entries = "".join(
        f"<url><loc>{base}{u}</loc><changefreq>{'weekly' if u in {'/', '/blog'} else 'monthly'}</changefreq></url>"
        for u in urls
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{entries}</urlset>"
    )
    return Response(content=xml, media_type="application/xml")


@app.get("/robots.txt", include_in_schema=False)
def robots_txt():
    body = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /t/\n"
        "Disallow: /platform\n"
        "Disallow: /api/\n"
        f"Sitemap: https://{PUBLIC_SITE_DOMAIN}/sitemap.xml\n"
    )
    return PlainTextResponse(body)


# -------------------- Auth UI Pages --------------------


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, workspace: str = Query(default="")):
    clean_ws = (workspace or "").strip().lower()
    return templates.TemplateResponse(
        request=request,
        name="public_login.html",
        context=_ctx(
            request,
            active_nav="login",
            extra={"prefilled_slug": clean_ws, "prefilled_tenant": None},
        ),
    )


@app.get("/signup", response_class=HTMLResponse)
def signup_page(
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
        context=_ctx(
            request,
            active_nav="signup",
            extra={"selected_plan": clean_plan, "selected_industry": clean_ind},
        ),
    )


@app.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="public_reset_password.html",
        context=_ctx(request, extra={"reset_mode": "request", "reset_token": ""}),
    )


# -------------------- Proxies to Oracle Backend (app.agentosbynextio.com) --------------------


@app.get("/invite/{token}")
def invite_redirect(token: str):
    return RedirectResponse(url=_app_url(f"/invite/{token}"), status_code=302)


@app.get("/reset-password/{token}")
def reset_password_redirect(token: str):
    return RedirectResponse(url=_app_url(f"/reset-password/{token}"), status_code=302)


@app.api_route("/api/public/{subpath:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy_public_api(subpath: str, request: Request):
    target_url = f"{APP_BACKEND_URL}/api/public/{subpath}"
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"

    forward_headers: dict[str, str] = {
        "x-forwarded-host": request.headers.get("host", PUBLIC_SITE_DOMAIN),
        "x-forwarded-proto": "https",
    }
    for h in ("content-type", "accept", "cookie", "user-agent"):
        val = request.headers.get(h)
        if val:
            forward_headers[h] = val

    body = await request.body()
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
            upstream = await client.request(
                method=request.method,
                url=target_url,
                headers=forward_headers,
                content=body if body else None,
            )
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Backend workspace API is temporarily unreachable. Please try again shortly.",
        )

    out = Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
    )
    for cookie_hdr in upstream.headers.get_list("set-cookie"):
        out.headers.append("set-cookie", cookie_hdr)
    return out


@app.api_route("/t/{slug}/api/website-brain/{subpath:path}", methods=["GET", "POST"])
async def proxy_website_widget_api(slug: str, subpath: str, request: Request):
    target_url = f"{APP_BACKEND_URL}/t/{slug}/api/website-brain/{subpath}"
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"
    headers = {}
    for h in ("content-type", "x-agentos-session-token"):
        if request.headers.get(h):
            headers[h] = request.headers[h]
    body = await request.body()
    async with httpx.AsyncClient(timeout=60.0) as client:
        upstream = await client.request(request.method, target_url, headers=headers, content=body or None)
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
    )


@app.get("/t/{rest:path}", include_in_schema=False)
def redirect_tenant_app(rest: str, request: Request):
    qs = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(url=_app_url(f"/t/{rest}{qs}"), status_code=302)


@app.get("/platform", include_in_schema=False)
@app.get("/platform/{rest:path}", include_in_schema=False)
def redirect_platform_admin(request: Request, rest: str = ""):
    qs = f"?{request.url.query}" if request.url.query else ""
    suffix = f"/{rest}" if rest else ""
    return RedirectResponse(url=_app_url(f"/platform{suffix}{qs}"), status_code=302)
