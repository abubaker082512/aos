from __future__ import annotations
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / '.env')

class Settings:
    env = os.getenv('AGENTOS_ENV', 'development')
    host = os.getenv('APP_HOST', '127.0.0.1')
    port = int(os.getenv('APP_PORT', '8000'))
    secret = os.getenv('APP_SECRET', 'change-me-development-secret')
    voice_whisper_model = os.getenv('AGENTOS_WHISPER_MODEL', 'base').strip()
    voice_piper_model = os.getenv('AGENTOS_PIPER_VOICE', 'en_US-lessac-medium').strip()

    pg_host = os.getenv('PG_HOST', '127.0.0.1')
    pg_port = int(os.getenv('PG_PORT', '5432'))
    pg_admin_db = os.getenv('PG_ADMIN_DB', 'postgres')
    pg_admin_user = os.getenv('PG_ADMIN_USER', 'postgres')
    pg_admin_password = os.getenv('PG_ADMIN_PASSWORD', 'postgres')
    master_db = os.getenv('MASTER_DB_NAME', 'agentos_master')
    tenant_db_prefix = os.getenv('TENANT_DB_PREFIX', 'agentos_tenant')
    tenant_db_provisioning = os.getenv('TENANT_DB_PROVISIONING', 'true').lower() in {'1','true','yes','on'}

    # Optional telephony test adapter. Keep credentials in environment variables;
    # they are never stored in tenant databases or returned by API endpoints.
    twilio_account_sid = os.getenv('TWILIO_ACCOUNT_SID', '').strip()
    twilio_auth_token = os.getenv('TWILIO_AUTH_TOKEN', '').strip()
    twilio_from_number = os.getenv('TWILIO_FROM_NUMBER', '').strip()
    twilio_public_base_url = os.getenv('TWILIO_PUBLIC_BASE_URL', '').strip().rstrip('/')
    twilio_trial_mode = os.getenv('TWILIO_TRIAL_MODE', 'true').lower() in {'1','true','yes','on'}
    public_base_url = os.getenv('AGENTOS_PUBLIC_BASE_URL', os.getenv('TWILIO_PUBLIC_BASE_URL', '')).strip().rstrip('/')

    # Public website & subdomain routing (agentosbynextio.com + app.agentosbynextio.com)
    public_site_domain = os.getenv('PUBLIC_SITE_DOMAIN', 'agentosbynextio.com').strip().lower()
    app_subdomain = os.getenv('APP_SUBDOMAIN', 'app.agentosbynextio.com').strip().lower()
    session_cookie_domain = os.getenv('SESSION_COOKIE_DOMAIN', '').strip() or None
    self_serve_signup_mode = os.getenv('SELF_SERVE_SIGNUP_MODE', 'instant').strip().lower()
    signup_rate_limit_per_hour = int(os.getenv('SIGNUP_RATE_LIMIT_PER_HOUR', '5') or '5')

    # Optional SMTP email settings for sending viewing schedule links
    smtp_host = os.getenv('SMTP_HOST', '').strip()
    smtp_port = int(os.getenv('SMTP_PORT', '587') or '587')
    smtp_user = os.getenv('SMTP_USER', '').strip()
    smtp_password = os.getenv('SMTP_PASSWORD', '').strip()
    smtp_from_email = os.getenv('SMTP_FROM_EMAIL', '').strip() or os.getenv('SMTP_USER', '').strip()

settings = Settings()
