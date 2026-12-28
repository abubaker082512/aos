"""Automated test suite for AgentOS Dark Cinematic Website, SEO Blog, and Multi-Company Auth."""
from __future__ import annotations

import re
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from backend.main import app
from backend.website import blog_data


def run_tests() -> None:
    client = TestClient(app)

    # 1. Verify Brand Assets + Dark CSS/JS Serve Cleanly
    for asset in (
        "/static/img/brand/agentos-emblem.png",
        "/static/img/brand/agentos-wordmark-centered.png",
        "/static/img/brand/agentos-wordmark-light.png",
        "/static/img/brand/agentos-wordmark-dark.png",
        "/static/img/brand/favicon.png",
        "/static/css/public_dark.css",
        "/static/js/public_dark.js",
    ):
        resp = client.get(asset)
        assert resp.status_code == 200, f"Asset {asset} failed: {resp.status_code}"
        assert len(resp.content) > 500, f"Asset {asset} unexpectedly small"
    print("[PASS] 1/8 Brand logos, centered wordmark, favicon, dark CSS & JS verified.")

    # 2. Verify All Core Public Dark Pages + Auth + Legal
    mkt_headers = {"host": "agentosbynextio.com", "x-forwarded-proto": "https"}
    checked_routes: list[tuple[str, str]] = [
        ("/", "Intelligence is"),
        ("/dark", "Intelligence is"),
        ("/features", "Everything needed to run"),
        ("/industries", "One platform. Built around"),
        ("/pricing", "AED 365"),
        ("/security", "One company."),
        ("/blog", "The AgentOS"),
        ("/about", "Nextio Branding Co."),
        ("/contact", "Send us a message"),
        ("/login", "One sign-in for every"),
        ("/signup", "Create your company workspace"),
        ("/forgot-password", "Forgot your password?"),
        ("/terms", "Terms of Service"),
        ("/privacy", "Privacy Policy"),
        ("/refund-policy", "Refund"),
    ]
    all_hrefs: set[str] = set()
    for route, expected_text in checked_routes:
        r = client.get(route, headers=mkt_headers)
        assert r.status_code == 200, f"Route {route} failed: {r.status_code}"
        assert expected_text in r.text, f"Expected '{expected_text}' in {route}"
        assert "public_dark.css" in r.text, f"Route {route} missing dark stylesheet"
        assert "agentos-emblem.png" in r.text, f"Route {route} missing emblem"
        for m in re.finditer(r'href="(https://agentosbynextio\.com/[^"#?]*)', r.text):
            all_hrefs.add(m.group(1).replace("https://agentosbynextio.com", "") or "/")
    print(f"[PASS] 2/8 All {len(checked_routes)} dark public/auth/legal pages render HTTP 200.")

    # 3. Verify Every SEO Blog Category & Every Blog Article + JSON-LD Schema
    for cat in blog_data.BLOG_CATEGORIES:
        if cat["slug"] == "all":
            continue
        rc = client.get(f"/blog/category/{cat['slug']}", headers=mkt_headers)
        assert rc.status_code == 200, f"Blog category {cat['slug']} failed"

    for post in blog_data.BLOG_POSTS:
        rp = client.get(f"/blog/{post['slug']}", headers=mkt_headers)
        assert rp.status_code == 200, f"Blog post {post['slug']} failed: {rp.status_code}"
        assert '"@type": "BlogPosting"' in rp.text, f"Missing BlogPosting schema in {post['slug']}"
        assert post["meta_description"][:30] in rp.text
    print(f"[PASS] 3/8 All {len(blog_data.BLOG_POSTS)} SEO blog articles + categories + JSON-LD verified.")

    # 4. Verify sitemap.xml & robots.txt
    r_sm = client.get("/sitemap.xml", headers=mkt_headers)
    assert r_sm.status_code == 200 and "application/xml" in r_sm.headers["content-type"]
    for post in blog_data.BLOG_POSTS:
        assert f"/blog/{post['slug']}" in r_sm.text
    r_rb = client.get("/robots.txt", headers=mkt_headers)
    assert r_rb.status_code == 200 and "Sitemap: https://agentosbynextio.com/sitemap.xml" in r_rb.text
    print("[PASS] 4/8 sitemap.xml & robots.txt verified.")

    # 5. Crawl Internal Links Collected Across All Pages (Zero Dead Links!)
    dead_links = []
    for href in sorted(all_hrefs):
        if href.startswith("/t/") or href.startswith("/platform") or href.startswith("/static/"):
            continue
        rl = client.get(href, headers=mkt_headers, follow_redirects=False)
        if rl.status_code not in {200, 302}:
            dead_links.append((href, rl.status_code))
    assert not dead_links, f"Found dead internal links: {dead_links}"
    print(f"[PASS] 5/8 All {len(all_hrefs)} internal links verified alive (0 dead links).")

    # 6. Verify Dual-Domain Routing Separation
    r_ws_redirect = client.get("/t/apex/", headers=mkt_headers, follow_redirects=False)
    assert r_ws_redirect.status_code == 302
    assert r_ws_redirect.headers["location"] == "https://app.agentosbynextio.com/t/apex/"

    app_headers = {"host": "app.agentosbynextio.com", "x-forwarded-proto": "https"}
    r_app_root = client.get("/", headers=app_headers, follow_redirects=False)
    assert r_app_root.status_code == 302
    assert r_app_root.headers["location"] == "https://agentosbynextio.com/login"
    print("[PASS] 6/8 Dual-domain routing (agentosbynextio.com <-> app.agentosbynextio.com) verified.")

    # 7. Verify Universal Login & Multi-Company Chooser
    with patch("backend.website.auth_service.authenticate_universal") as mock_auth:
        mock_auth.return_value = {
            "mode": "select_workspace",
            "workspaces": [
                {"slug": "apex", "business_name": "Apex Realty", "industry_name": "Real Estate", "role_code": "OWNER"},
                {"slug": "marina-luxe", "business_name": "Marina Luxe", "industry_name": "Real Estate", "role_code": "AGENT"},
            ],
        }
        r_multi = client.post(
            "/api/public/auth/login",
            headers=mkt_headers,
            json={"email": "broker@nextio.ae", "password": "Password123!"},
        )
        assert r_multi.status_code == 200 and r_multi.json()["mode"] == "select_workspace"

        mock_auth.return_value = {
            "mode": "authenticated",
            "workspace": {
                "slug": "marina-luxe",
                "business_name": "Marina Luxe",
                "industry_name": "Real Estate",
                "role_code": "OWNER",
                "user_id": "11111111-2222-3333-4444-555555555555",
                "user_email": "broker@nextio.ae",
            },
            "workspaces": [{"slug": "marina-luxe", "business_name": "Marina Luxe", "role_code": "OWNER"}],
        }
        r_single = client.post(
            "/api/public/auth/login",
            headers=mkt_headers,
            json={"email": "broker@nextio.ae", "password": "Password123!", "workspace": "marina-luxe"},
        )
        assert r_single.status_code == 200
        assert r_single.json()["redirect"] == "https://app.agentosbynextio.com/t/marina-luxe/"
    print("[PASS] 7/8 Universal single & multi-company login flows verified.")

    # 8. Verify Signup, Invite & Enquiry APIs
    with patch("backend.website.auth_service.register_company_signup") as mock_signup:
        mock_signup.return_value = {
            "status": "PROVISIONED",
            "tenant": {"slug": "creek-partners", "business_name": "Creek Partners"},
            "user": {"id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"},
            "workspaces": [{"slug": "creek-partners", "business_name": "Creek Partners", "role_code": "OWNER"}],
        }
        r_su = client.post(
            "/api/public/auth/signup",
            headers=mkt_headers,
            json={
                "business_name": "Creek Partners",
                "slug": "creek-partners",
                "industry_code": "real_estate",
                "owner_name": "Tariq",
                "owner_email": "tariq@creek.ae",
                "password": "Password123!",
                "plan_code": "trial",
            },
        )
        assert r_su.status_code == 200
        assert r_su.json()["redirect"] == "https://app.agentosbynextio.com/t/creek-partners/?welcome=1"

    with patch("backend.website.auth_service.create_public_enquiry") as mock_enq:
        mock_enq.return_value = {"id": "enq-1", "enquiry_type": "demo", "full_name": "Sara", "email": "sara@agency.ae"}
        r_enq = client.post(
            "/api/public/enquiries",
            headers=mkt_headers,
            json={"enquiry_type": "demo", "full_name": "Sara", "email": "sara@agency.ae"},
        )
        assert r_enq.status_code == 200 and r_enq.json()["ok"] is True
    print("[PASS] 8/8 Self-serve signup & enquiry submission APIs verified.")
    print("\nALL 8/8 COMPLETE DARK WEBSITE, SEO BLOG & MULTI-DOMAIN CHECKS PASSED!")


if __name__ == "__main__":
    run_tests()
