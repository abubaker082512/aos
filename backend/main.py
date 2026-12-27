from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from backend.core.config import settings, ROOT
from backend.platform.routes import router as platform_router
from backend.tenant.routes import router as tenant_router
from backend.website.domains import app_url, classify_host, is_production_domain_request
from backend.website.routes import router as public_website_router
from backend.brain.channels.website_routes import (
    router as website_brain_router,
)

app = FastAPI(title="AgentOS Platform Core", version="2.1.0-phase4-saas")


@app.middleware("http")
async def dual_domain_routing_middleware(request: Request, call_next):
    """Enforce clean separation between agentosbynextio.com and app.agentosbynextio.com in production."""
    path = request.url.path or "/"
    mode = classify_host(request)
    if mode == "marketing" and is_production_domain_request(request):
        # Allow public embeddable website-brain APIs & static/media on any host,
        # but redirect tenant workspace UI & platform console to app.agentosbynextio.com
        is_public_widget_api = "/api/website-brain" in path
        if (path.startswith("/t/") and not is_public_widget_api) or path.startswith("/platform"):
            qs = f"?{request.url.query}" if request.url.query else ""
            return RedirectResponse(url=app_url(request, f"{path}{qs}"), status_code=302)
    return await call_next(request)


app.include_router(website_brain_router)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret,
    https_only=settings.env == "production",
    same_site="lax",
    domain=settings.session_cookie_domain,
)

app.mount(
    "/static",
    StaticFiles(directory=str(ROOT / "backend/static")),
    name="static",
)

MEDIA_ROOT = ROOT / "storage" / "media"
MEDIA_ROOT.mkdir(parents=True, exist_ok=True)

app.mount(
    "/media",
    StaticFiles(directory=str(MEDIA_ROOT)),
    name="media",
)

app.include_router(public_website_router)
app.include_router(platform_router)
app.include_router(tenant_router)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "agentos-platform-core",
        "environment": settings.env,
        "phase": "2A",
    }
