from __future__ import annotations
import json, re, secrets, uuid
from pathlib import Path
from psycopg import sql
from psycopg.rows import dict_row
import psycopg
from backend.core.config import settings, ROOT
from backend.core.db import master_conn, admin_conn
from backend.core.security import decrypt_secret, encrypt_secret, hash_password

SLUG_RE = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')


def audit(admin_id, action: str, entity_type=None, entity_id=None, details=None, ip=None):
    with master_conn() as conn:
        conn.execute(
            "INSERT INTO platform_audit_logs(admin_id,action,entity_type,entity_id,details,ip_address) VALUES(%s,%s,%s,%s,%s::jsonb,%s)",
            (admin_id, action, entity_type, str(entity_id) if entity_id else None, json.dumps(details or {}), ip),
        )


def dashboard_stats():
    with master_conn() as conn:
        return conn.execute("""
            SELECT
              COUNT(*)::int AS total_tenants,
              COUNT(*) FILTER (WHERE status='ACTIVE')::int AS active_tenants,
              COUNT(*) FILTER (WHERE status='PENDING')::int AS pending_tenants,
              COUNT(*) FILTER (WHERE database_status='READY')::int AS provisioned_databases,
              COUNT(*) FILTER (WHERE created_at >= NOW()-INTERVAL '30 days')::int AS new_this_month
            FROM platform_tenants
        """).fetchone()


def list_tenants(search='', status='', industry=''):
    clauses=[]; params=[]
    if search:
        clauses.append("(LOWER(t.business_name) LIKE %s OR LOWER(t.slug) LIKE %s OR LOWER(t.owner_email) LIKE %s)")
        q=f"%{search.lower()}%"; params += [q,q,q]
    if status:
        clauses.append("t.status=%s"); params.append(status)
    if industry:
        clauses.append("t.industry_code=%s"); params.append(industry)
    where = (' WHERE ' + ' AND '.join(clauses)) if clauses else ''
    with master_conn() as conn:
        return conn.execute(f"""
            SELECT t.*, i.display_name AS industry_name, p.name AS plan_name,
                   p.tenant_user_limit AS plan_user_limit,
                   COALESCE(t.user_limit_override,p.tenant_user_limit) AS effective_user_limit,
                   d.database_name, d.status AS db_record_status
            FROM platform_tenants t
            JOIN industry_catalog i ON i.code=t.industry_code
            JOIN subscription_plans p ON p.code=t.plan_code
            LEFT JOIN tenant_databases d ON d.tenant_id=t.id
            {where}
            ORDER BY t.created_at DESC
        """, params).fetchall()


def get_tenant(tenant_id):
    with master_conn() as conn:
        return conn.execute("""
            SELECT t.*, i.display_name industry_name, p.name plan_name,
                   p.tenant_user_limit AS plan_user_limit,
                   COALESCE(t.user_limit_override,p.tenant_user_limit) AS effective_user_limit,
                   d.database_name,d.database_host,d.database_port,d.database_user,
                   d.schema_version,d.status db_record_status,d.provisioned_at,
                   d.last_health_check_at,d.last_health_status
            FROM platform_tenants t
            JOIN industry_catalog i ON i.code=t.industry_code
            JOIN subscription_plans p ON p.code=t.plan_code
            LEFT JOIN tenant_databases d ON d.tenant_id=t.id
            WHERE t.id=%s
        """, (tenant_id,)).fetchone()


def catalogs():
    with master_conn() as conn:
        industries=conn.execute("SELECT code,display_name FROM industry_catalog WHERE enabled=true ORDER BY display_name").fetchall()
        plans=conn.execute("SELECT code,name,monthly_price,tenant_user_limit FROM subscription_plans WHERE status='ACTIVE' ORDER BY monthly_price").fetchall()
        return {'industries': industries, 'plans': plans}


def create_tenant(data, admin_id):
    slug=(data.get('slug') or '').strip().lower()
    if not SLUG_RE.match(slug):
        raise ValueError('Slug may contain lowercase letters, numbers and hyphens only.')

    required=['business_name','industry_code','owner_name','owner_email']
    for field in required:
        if not str(data.get(field) or '').strip():
            raise ValueError(f'{field.replace("_"," ").title()} is required.')

    user_limit = data.get('user_limit_override')
    if user_limit in ('', None):
        user_limit = None
    else:
        try:
            user_limit = int(user_limit)
        except Exception:
            raise ValueError('Maximum users must be a number.')
        if user_limit < 1:
            raise ValueError('Maximum users must be at least 1.')

    with master_conn() as conn:
        row=conn.execute("""
            INSERT INTO platform_tenants(
              slug,business_name,industry_code,owner_name,owner_email,owner_phone,
              company_email,company_phone,country,city,timezone,plan_code,status,
              subscription_status,notes,created_by,user_limit_override
            ) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'PENDING','TRIAL',%s,%s,%s)
            RETURNING *
        """, (
            slug, data['business_name'].strip(), data['industry_code'], data['owner_name'].strip(),
            data['owner_email'].strip().lower(), data.get('owner_phone'), data.get('company_email'),
            data.get('company_phone'), data.get('country'), data.get('city'),
            data.get('timezone') or 'Asia/Dubai', data.get('plan_code') or 'trial',
            data.get('notes'), admin_id, user_limit
        )).fetchone()

    audit(
        admin_id,
        'TENANT_CREATED',
        'tenant',
        row['id'],
        {
            'slug': slug,
            'industry': row['industry_code'],
            'user_limit_override': user_limit,
        },
    )
    return row


def update_tenant(tenant_id, data, admin_id):
    allowed=['business_name','owner_name','owner_email','owner_phone','company_email','company_phone','country','city','timezone','plan_code','notes']
    sets=[]; params=[]
    for k in allowed:
        if k in data:
            sets.append(f"{k}=%s"); params.append(data[k])
    if not sets: return get_tenant(tenant_id)
    sets.append("updated_at=NOW()")
    params.append(tenant_id)
    with master_conn() as conn:
        row=conn.execute(f"UPDATE platform_tenants SET {','.join(sets)} WHERE id=%s RETURNING *",params).fetchone()
    if not row: raise ValueError('Tenant not found.')
    audit(admin_id,'TENANT_UPDATED','tenant',tenant_id,{'fields':list(data.keys())})
    return row


def change_status(tenant_id, status, admin_id):
    allowed={'ACTIVE','SUSPENDED','PENDING','ARCHIVED'}
    if status not in allowed: raise ValueError('Invalid tenant status.')
    with master_conn() as conn:
        row=conn.execute("""
            UPDATE platform_tenants SET status=%s, updated_at=NOW(),
              activated_at=CASE WHEN %s='ACTIVE' AND activated_at IS NULL THEN NOW() ELSE activated_at END
            WHERE id=%s RETURNING *
        """,(status,status,tenant_id)).fetchone()
    if not row: raise ValueError('Tenant not found.')
    audit(admin_id,'TENANT_STATUS_CHANGED','tenant',tenant_id,{'status':status})
    return row


def provision_tenant(tenant_id, admin_id, owner_password=None):
    if not settings.tenant_db_provisioning:
        raise ValueError('Tenant database provisioning is disabled.')
    tenant=get_tenant(tenant_id)
    if not tenant: raise ValueError('Tenant not found.')
    if tenant.get('database_name') and tenant.get('db_record_status') == 'READY':
        return tenant

    suffix=str(tenant_id).replace('-','')[:8]
    safe_slug=tenant['slug'].replace('-','_')[:40]
    db_name=f"{settings.tenant_db_prefix}_{safe_slug}_{suffix}".lower()
    db_user=f"agt_{suffix}".lower()
    db_password=secrets.token_urlsafe(24)

    with master_conn() as conn:
        job=conn.execute("INSERT INTO platform_provision_jobs(tenant_id,status,started_at) VALUES(%s,'RUNNING',NOW()) RETURNING id",(tenant_id,)).fetchone()
        conn.execute("UPDATE platform_tenants SET database_status='PROVISIONING',updated_at=NOW() WHERE id=%s",(tenant_id,))

    try:
        with admin_conn(autocommit=True) as conn:
            role_stmt = (
                sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}")
                if conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (db_user,)).fetchone()
                else sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}")
            ).format(sql.Identifier(db_user), sql.Literal(db_password))
            conn.execute(role_stmt)

            if not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (db_name,)).fetchone():
                conn.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {}").format(
                        sql.Identifier(db_name),
                        sql.Identifier(db_user),
                    )
                )

        tenant_dsn=dict(host=settings.pg_host,port=settings.pg_port,dbname=db_name,user=db_user,password=db_password,row_factory=dict_row)
        with psycopg.connect(**tenant_dsn) as tconn:
            common=(ROOT/'database/tenant_templates/common_schema.sql').read_text(encoding='utf-8')
            tconn.execute(common)

            access_schema=ROOT/'database/tenant_templates/access_control.sql'
            if access_schema.exists():
                tconn.execute(access_schema.read_text(encoding='utf-8'))

            module=ROOT/f"database/tenant_templates/{tenant['industry_code']}.sql"
            if module.exists():
                tconn.execute(module.read_text(encoding='utf-8'))

            # Fresh tenant databases need the same Brain session foundation as
            # existing workspaces before communication/call modules can attach
            # voice conversations to the model runtime.
            for brain_schema_name in (
                'brain_phase2f.sql',
                'website_brain_phase2h_a1.sql',
            ):
                brain_schema=ROOT/'database'/'tenant_templates'/brain_schema_name
                if brain_schema.exists():
                    tconn.execute(brain_schema.read_text(encoding='utf-8'))
            if tenant.get('industry_code') == 'real_estate':
                for brain_schema_name in (
                    'website_brain_phase2h_a5.sql',
                    'website_brain_phase2h_a7.sql',
                ):
                    brain_schema=ROOT/'database'/'tenant_templates'/brain_schema_name
                    if brain_schema.exists():
                        tconn.execute(brain_schema.read_text(encoding='utf-8'))

            communication_schema=ROOT/'database/tenant_templates/common_phase2d.sql'
            if communication_schema.exists():
                tconn.execute(communication_schema.read_text(encoding='utf-8'))

            campaigns_schema=ROOT/'database/tenant_templates/campaigns.sql'
            if campaigns_schema.exists():
                tconn.execute(campaigns_schema.read_text(encoding='utf-8'))

            tconn.execute(
                "INSERT INTO tenant_identity(id,slug,business_name,industry_code) VALUES(%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET slug=EXCLUDED.slug,business_name=EXCLUDED.business_name,industry_code=EXCLUDED.industry_code",
                (tenant_id,tenant['slug'],tenant['business_name'],tenant['industry_code'])
            )

            owner_role=tconn.execute("SELECT id FROM roles WHERE code='OWNER' LIMIT 1").fetchone()
            if owner_role:
                password_hash = hash_password(owner_password) if owner_password else None
                existing_owner=tconn.execute(
                    "SELECT id FROM tenant_users WHERE LOWER(email)=LOWER(%s) LIMIT 1",
                    (tenant['owner_email'],)
                ).fetchone()

                if existing_owner:
                    if password_hash:
                        tconn.execute(
                            "UPDATE tenant_users SET full_name=%s,password_hash=%s,role='OWNER',role_id=%s,status='ACTIVE',updated_at=NOW() WHERE id=%s",
                            (tenant['owner_name'],password_hash,owner_role['id'],existing_owner['id'])
                        )
                    else:
                        tconn.execute(
                            "UPDATE tenant_users SET full_name=%s,role='OWNER',role_id=%s,status='ACTIVE',updated_at=NOW() WHERE id=%s",
                            (tenant['owner_name'],owner_role['id'],existing_owner['id'])
                        )
                else:
                    tconn.execute(
                        "INSERT INTO tenant_users(full_name,email,password_hash,role,role_id,status) VALUES(%s,%s,%s,'OWNER',%s,'ACTIVE')",
                        (tenant['owner_name'],tenant['owner_email'],password_hash,owner_role['id'])
                    )

            tconn.commit()

        with master_conn() as conn:
            conn.execute("""
              INSERT INTO tenant_databases(tenant_id,database_name,database_host,database_port,database_user,database_password_cipher,status,provisioned_at)
              VALUES(%s,%s,%s,%s,%s,%s,'READY',NOW())
              ON CONFLICT(tenant_id) DO UPDATE SET database_name=EXCLUDED.database_name,database_host=EXCLUDED.database_host,
                database_port=EXCLUDED.database_port,database_user=EXCLUDED.database_user,database_password_cipher=EXCLUDED.database_password_cipher,
                status='READY',provisioned_at=NOW(),updated_at=NOW()
            """,(tenant_id,db_name,settings.pg_host,settings.pg_port,db_user,encrypt_secret(db_password)))
            conn.execute("UPDATE platform_tenants SET database_status='READY',status=CASE WHEN status='PENDING' THEN 'ACTIVE' ELSE status END, updated_at=NOW(), activated_at=COALESCE(activated_at,NOW()) WHERE id=%s",(tenant_id,))
            conn.execute("UPDATE platform_provision_jobs SET status='DONE',finished_at=NOW(),message='Tenant database created successfully' WHERE id=%s",(job['id'],))
        audit(admin_id,'TENANT_DATABASE_PROVISIONED','tenant',tenant_id,{'database_name':db_name})
        try:
            from backend.website import auth_service
            from backend.tenant import service as t_srv
            full_t = t_srv.get_tenant_by_slug(tenant['slug'])
            if full_t:
                auth_service.sync_tenant_directory(full_t)
        except Exception:
            pass
        return get_tenant(tenant_id)
    except Exception as exc:
        with master_conn() as conn:
            conn.execute("UPDATE platform_tenants SET database_status='FAILED',updated_at=NOW() WHERE id=%s",(tenant_id,))
            conn.execute("UPDATE platform_provision_jobs SET status='FAILED',finished_at=NOW(),message=%s WHERE id=%s",(str(exc),job['id']))
        raise


def recent_audit(limit=50):
    with master_conn() as conn:
        return conn.execute("""
            SELECT a.*, p.full_name admin_name, p.email admin_email
            FROM platform_audit_logs a LEFT JOIN platform_admins p ON p.id=a.admin_id
            ORDER BY a.created_at DESC LIMIT %s
        """,(limit,)).fetchall()


def recent_jobs(limit=30):
    with master_conn() as conn:
        return conn.execute("""
            SELECT j.*,t.business_name,t.slug FROM platform_provision_jobs j
            JOIN platform_tenants t ON t.id=j.tenant_id
            ORDER BY j.created_at DESC LIMIT %s
        """,(limit,)).fetchall()


def _tenant_runtime_conn(tenant):
    if not tenant or tenant.get('database_status') != 'READY' or tenant.get('db_record_status') != 'READY':
        raise ValueError('Tenant database is not ready.')
    cipher = tenant.get('database_password_cipher')
    if not cipher and tenant.get('id'):
        with master_conn() as conn:
            row = conn.execute(
                "SELECT database_password_cipher FROM tenant_databases WHERE tenant_id=%s",
                (tenant['id'],),
            ).fetchone()
            cipher = row['database_password_cipher'] if row else None
    if not cipher:
        raise ValueError('Tenant database credentials are missing.')
    return psycopg.connect(
        host=tenant['database_host'],
        port=tenant['database_port'],
        dbname=tenant['database_name'],
        user=tenant['database_user'],
        password=decrypt_secret(cipher),
        row_factory=dict_row,
    )


def tenant_access_summary(tenant_id):
    tenant = get_tenant(tenant_id)
    if not tenant:
        raise ValueError('Tenant not found.')

    active_users = 0
    total_users = 0

    if tenant.get('database_status') == 'READY' and tenant.get('db_record_status') == 'READY':
        try:
            with _tenant_runtime_conn(tenant) as conn:
                active_users = int(conn.execute(
                    "SELECT COUNT(*)::int AS count FROM tenant_users WHERE status='ACTIVE'"
                ).fetchone()['count'] or 0)
                total_users = int(conn.execute(
                    "SELECT COUNT(*)::int AS count FROM tenant_users"
                ).fetchone()['count'] or 0)
        except Exception:
            active_users = 0
            total_users = 0

    limit = tenant.get('effective_user_limit')

    return {
        'tenant_id': tenant['id'],
        'active_users': active_users,
        'total_users': total_users,
        'user_limit_override': tenant.get('user_limit_override'),
        'plan_user_limit': tenant.get('plan_user_limit'),
        'effective_user_limit': limit,
        'remaining': None if limit is None else max(int(limit)-active_users,0),
    }


DEFAULT_PLATFORM_SETTINGS = {
    'platform_name': 'AgentOS',
    'support_email': 'support@agentosbynextio.com',
    'default_country': 'UAE',
    'default_timezone': 'Asia/Dubai',
    'default_calling_window_start': '09:00',
    'default_calling_window_end': '18:00',
    'default_ai_provider': 'gemini',
    'default_ai_model': 'gemini-2.5-flash',
    'dncr_enforcement_enabled': True,
    'byon_onboarding_enabled': True,
    'self_serve_signup_mode': 'instant',
}


def get_platform_settings():
    out = dict(DEFAULT_PLATFORM_SETTINGS)
    with master_conn() as conn:
        rows = conn.execute("SELECT key, value_json FROM platform_settings").fetchall()
        for r in rows:
            if r['key'] == 'global_config' and isinstance(r['value_json'], dict):
                out.update(r['value_json'])
        channels_table = conn.execute("SELECT to_regclass('public.tenant_phone_channels') AS t").fetchone()
        channels = []
        if channels_table and channels_table['t']:
            channels = conn.execute("""
                SELECT c.id, c.tenant_id, t.slug, t.business_name, c.channel_type,
                       c.provider, c.phone_number, c.status, c.updated_at
                FROM tenant_phone_channels c
                JOIN platform_tenants t ON t.id = c.tenant_id
                ORDER BY c.updated_at DESC
            """).fetchall()
    return {'settings': out, 'channels': list(channels)}


def save_platform_settings(data, admin_id):
    clean = dict(DEFAULT_PLATFORM_SETTINGS)
    for k in DEFAULT_PLATFORM_SETTINGS:
        if k in data:
            val = data[k]
            if isinstance(DEFAULT_PLATFORM_SETTINGS[k], bool):
                clean[k] = bool(val)
            else:
                clean[k] = str(val or '').strip()[:200]
    with master_conn() as conn:
        conn.execute(
            """
            INSERT INTO platform_settings(key, value_json, updated_at)
            VALUES('global_config', %s::jsonb, NOW())
            ON CONFLICT(key) DO UPDATE SET value_json=EXCLUDED.value_json, updated_at=NOW()
            """,
            (json.dumps(clean),),
        )
    audit(admin_id, 'PLATFORM_SETTINGS_UPDATED', 'platform_settings', 'global_config', clean)
    return get_platform_settings()


def set_tenant_user_limit(tenant_id, max_users, admin_id):
    if max_users in ('', None):
        clean = None
    else:
        try:
            clean = int(max_users)
        except Exception:
            raise ValueError('Maximum users must be a number.')
        if clean < 1:
            raise ValueError('Maximum users must be at least 1.')

    with master_conn() as conn:
        row = conn.execute(
            """
            UPDATE platform_tenants
            SET user_limit_override=%s,updated_at=NOW()
            WHERE id=%s
            RETURNING id
            """,
            (clean, tenant_id),
        ).fetchone()

    if not row:
        raise ValueError('Tenant not found.')

    audit(
        admin_id,
        'TENANT_USER_LIMIT_CHANGED',
        'tenant',
        tenant_id,
        {'user_limit_override': clean},
    )
    return tenant_access_summary(tenant_id)


def reset_tenant_owner_password(tenant_id, password, admin_id):
    if len(password or '') < 8:
        raise ValueError('Owner password must be at least 8 characters.')

    tenant = get_tenant(tenant_id)
    if not tenant:
        raise ValueError('Tenant not found.')

    with _tenant_runtime_conn(tenant) as conn:
        access_schema=ROOT/'database/tenant_templates/access_control.sql'
        if access_schema.exists():
            conn.execute(access_schema.read_text(encoding='utf-8'))

        owner_role = conn.execute(
            "SELECT id FROM roles WHERE code='OWNER' LIMIT 1"
        ).fetchone()

        if not owner_role:
            raise ValueError('Owner role is missing in tenant database.')

        existing = conn.execute(
            "SELECT id FROM tenant_users WHERE LOWER(email)=LOWER(%s) LIMIT 1",
            (tenant['owner_email'],),
        ).fetchone()

        password_hash = hash_password(password)

        if existing:
            conn.execute(
                """
                UPDATE tenant_users
                SET full_name=%s,password_hash=%s,role='OWNER',role_id=%s,status='ACTIVE',updated_at=NOW()
                WHERE id=%s
                """,
                (
                    tenant['owner_name'],
                    password_hash,
                    owner_role['id'],
                    existing['id'],
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO tenant_users(
                    full_name,email,password_hash,role,role_id,status,created_at,updated_at
                )
                VALUES(%s,%s,%s,'OWNER',%s,'ACTIVE',NOW(),NOW())
                """,
                (
                    tenant['owner_name'],
                    tenant['owner_email'],
                    password_hash,
                    owner_role['id'],
                ),
            )
        conn.commit()

    audit(
        admin_id,
        'TENANT_OWNER_PASSWORD_RESET',
        'tenant',
        tenant_id,
        {'owner_email': tenant['owner_email']},
    )

    return {'ok': True}
