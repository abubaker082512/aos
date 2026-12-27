from __future__ import annotations
import getpass, os, secrets, sys
from pathlib import Path
import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def ask(label, default=None, secret=False):
    suffix=f' [{default}]' if default is not None else ''
    value=(getpass.getpass(label+suffix+': ') if secret else input(label+suffix+': ')).strip()
    return value or default

print('\nAgentOS Platform Core - Phase 1 Setup\n')
host=ask('PostgreSQL host','127.0.0.1'); port=int(ask('PostgreSQL port','5432'))
user=ask('PostgreSQL admin user','postgres'); password=ask('PostgreSQL admin password',secret=True)
master=ask('Master database name','agentos_master'); prefix=ask('Tenant database prefix','agentos_tenant')
admin_name=ask('Super Admin full name','AgentOS Administrator'); admin_email=ask('Super Admin email','admin@agentos.local').lower()
admin_password=ask('Super Admin password',secret=True)
if not admin_password or len(admin_password)<8: raise SystemExit('Super Admin password must be at least 8 characters.')
app_secret=secrets.token_urlsafe(48)

admin_dsn=dict(host=host,port=port,dbname='postgres',user=user,password=password,autocommit=True)
with psycopg.connect(**admin_dsn) as conn:
    if not conn.execute('SELECT 1 FROM pg_database WHERE datname=%s',(master,)).fetchone():
        conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(master)))
        print(f'Created database: {master}')
    else: print(f'Database already exists: {master}')

schema=(ROOT/'database/master/schema.sql').read_text(encoding='utf-8')
with psycopg.connect(host=host,port=port,dbname=master,user=user,password=password) as conn:
    conn.execute(schema); conn.commit()

# import only after env values known
import bcrypt
pwd_hash=bcrypt.hashpw(admin_password.encode(),bcrypt.gensalt(rounds=12)).decode()
with psycopg.connect(host=host,port=port,dbname=master,user=user,password=password) as conn:
    conn.execute('''INSERT INTO platform_admins(full_name,email,password_hash,role,status)
                    VALUES(%s,%s,%s,'SUPER_ADMIN','ACTIVE')
                    ON CONFLICT(email) DO UPDATE SET full_name=EXCLUDED.full_name,password_hash=EXCLUDED.password_hash,status='ACTIVE',updated_at=NOW()''',
                 (admin_name,admin_email,pwd_hash)); conn.commit()

env=f'''AGENTOS_ENV=development
APP_HOST=127.0.0.1
APP_PORT=8000
APP_SECRET={app_secret}

PG_HOST={host}
PG_PORT={port}
PG_ADMIN_DB=postgres
PG_ADMIN_USER={user}
PG_ADMIN_PASSWORD={password}
MASTER_DB_NAME={master}

TENANT_DB_PREFIX={prefix}
TENANT_DB_PROVISIONING=true
'''
(ROOT/'.env').write_text(env,encoding='utf-8')
print('\nSetup complete.')
print('Run: run.cmd')
print('Open: http://127.0.0.1:8000/platform')
print(f'Login: {admin_email}\n')
