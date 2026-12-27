from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.core.db import master_conn
from backend.core.config import settings

with master_conn() as conn:
    admin=conn.execute('SELECT COUNT(*) n FROM platform_admins').fetchone()['n']
    tenants=conn.execute('SELECT COUNT(*) n FROM platform_tenants').fetchone()['n']
    industries=conn.execute('SELECT COUNT(*) n FROM industry_catalog WHERE enabled=true').fetchone()['n']
print('AgentOS Platform Core check: PASS')
print('Master DB:',settings.master_db)
print('Platform admins:',admin)
print('Tenants:',tenants)
print('Enabled industries:',industries)
