from __future__ import annotations
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.encoders import jsonable_encoder
from fastapi.templating import Jinja2Templates
from backend.core.db import master_conn
from backend.core.security import verify_password
from backend.platform import service
from backend.platform import guide_service
from backend.core.config import ROOT

router=APIRouter()
templates=Jinja2Templates(directory=str(ROOT/'backend/templates'))


def admin_required(request: Request):
    admin_id=request.session.get('platform_admin_id')
    if not admin_id:
        raise HTTPException(status_code=401,detail='Authentication required')
    with master_conn() as conn:
        admin=conn.execute("SELECT id,full_name,email,role,status FROM platform_admins WHERE id=%s",(admin_id,)).fetchone()
    if not admin or admin['status']!='ACTIVE':
        request.session.clear(); raise HTTPException(status_code=401,detail='Authentication required')
    return admin

@router.get('/platform/login', response_class=HTMLResponse)
def login_page(request: Request):
    if request.session.get('platform_admin_id'):
        return RedirectResponse('/platform',status_code=302)
    return templates.TemplateResponse(request=request, name='platform_login.html', context={})

@router.post('/api/platform/login')
async def login(request: Request):
    data=await request.json()
    email=(data.get('email') or '').strip().lower(); password=data.get('password') or ''
    with master_conn() as conn:
        admin=conn.execute("SELECT * FROM platform_admins WHERE email=%s",(email,)).fetchone()
        if not admin or admin['status']!='ACTIVE' or not verify_password(password,admin['password_hash']):
            raise HTTPException(status_code=401,detail='Invalid email or password')
        conn.execute("UPDATE platform_admins SET last_login_at=NOW() WHERE id=%s",(admin['id'],))
    request.session['platform_admin_id']=str(admin['id'])
    service.audit(admin['id'],'PLATFORM_LOGIN','admin',admin['id'],ip=request.client.host if request.client else None)
    return {'ok':True}

@router.post('/api/platform/logout')
def logout(request: Request):
    admin_id=request.session.get('platform_admin_id')
    if admin_id: service.audit(admin_id,'PLATFORM_LOGOUT','admin',admin_id)
    request.session.clear(); return {'ok':True}

@router.get('/platform', response_class=HTMLResponse)
def dashboard(request: Request):
    try: admin=admin_required(request)
    except HTTPException: return RedirectResponse('/platform/login',status_code=302)
    return templates.TemplateResponse(request=request, name='platform_dashboard.html', context={'admin':admin})


@router.get('/platform/guides', response_class=HTMLResponse)
def guide_publish_page(request: Request):
    try:
        admin = admin_required(request)
    except HTTPException:
        return RedirectResponse('/platform/login', status_code=302)
    return templates.TemplateResponse(
        request=request,
        name='platform_guide.html',
        context={'admin': admin},
    )

@router.get('/api/platform/me')
def me(request: Request): return admin_required(request)

@router.get('/api/platform/stats')
def stats(request: Request): admin_required(request); return service.dashboard_stats()

@router.get('/api/platform/catalogs')
def catalogs(request: Request): admin_required(request); return service.catalogs()

@router.get('/api/platform/tenants')
def tenants(request: Request, search:str='', status:str='', industry:str=''):
    admin_required(request); return service.list_tenants(search,status,industry)

@router.get('/api/platform/tenants/{tenant_id}')
def tenant_detail(tenant_id:str,request:Request):
    admin_required(request); row=service.get_tenant(tenant_id)
    if not row: raise HTTPException(404,'Tenant not found')
    return row

@router.post('/api/platform/tenants')
async def create_tenant(request:Request):
    admin=admin_required(request); data=await request.json()
    try:
        if data.get('provision_now') and len(data.get('owner_password') or '') < 8:
            raise ValueError('Owner password must be at least 8 characters when provisioning now.')
        row=service.create_tenant(data,admin['id'])
    except Exception as exc: raise HTTPException(400,str(exc))
    if data.get('provision_now'):
        try: row=service.provision_tenant(row['id'],admin['id'],data.get('owner_password') or None)
        except Exception as exc: return JSONResponse(jsonable_encoder({'ok':False,'tenant':row,'provision_error':str(exc)}), status_code=207)
    return {'ok':True,'tenant':row}

@router.patch('/api/platform/tenants/{tenant_id}')
async def edit_tenant(tenant_id:str,request:Request):
    admin=admin_required(request); data=await request.json()
    try: return {'ok':True,'tenant':service.update_tenant(tenant_id,data,admin['id'])}
    except Exception as exc: raise HTTPException(400,str(exc))

@router.post('/api/platform/tenants/{tenant_id}/status')
async def set_status(tenant_id:str,request:Request):
    admin=admin_required(request); data=await request.json()
    try: return {'ok':True,'tenant':service.change_status(tenant_id,data.get('status'),admin['id'])}
    except Exception as exc: raise HTTPException(400,str(exc))

@router.post('/api/platform/tenants/{tenant_id}/provision')
def provision(tenant_id:str,request:Request):
    admin=admin_required(request)
    try: return {'ok':True,'tenant':service.provision_tenant(tenant_id,admin['id'])}
    except Exception as exc: raise HTTPException(400,str(exc))

@router.get('/api/platform/audit')
def audits(request:Request,limit:int=50): admin_required(request); return service.recent_audit(min(max(limit,1),200))


@router.get('/api/platform/guides')
def guide_versions(request: Request):
    admin_required(request)
    return jsonable_encoder(guide_service.list_versions())


@router.get('/api/platform/guides/{version_id}')
def guide_version_get(version_id: str, request: Request):
    admin_required(request)
    row = guide_service.get_version(version_id)
    if not row:
        raise HTTPException(status_code=404, detail='Guide version not found')
    return jsonable_encoder(row)


@router.post('/api/platform/guides')
async def guide_draft_create(request: Request):
    admin = admin_required(request)
    data = await request.json()
    try:
        row = guide_service.create_draft(
            admin_id=str(admin['id']),
            file_name=data.get('file_name'),
            content=data.get('content'),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    service.audit(
        admin['id'], 'GUIDE_DRAFT_CREATED', 'agent_guide', row['id'],
        details={'version': row['version'], 'file_name': row['file_name']},
        ip=request.client.host if request.client else None,
    )
    return jsonable_encoder({'ok': True, 'guide': row})


@router.post('/api/platform/guides/{version_id}/publish')
def guide_publish(version_id: str, request: Request):
    admin = admin_required(request)
    row = guide_service.publish_version(
        version_id=version_id,
        admin_id=str(admin['id']),
    )
    if not row:
        raise HTTPException(status_code=404, detail='Guide version not found')
    service.audit(
        admin['id'], 'GUIDE_VERSION_PUBLISHED', 'agent_guide', row['id'],
        details={'version': row['version'], 'file_name': row['file_name']},
        ip=request.client.host if request.client else None,
    )
    return jsonable_encoder({'ok': True, 'guide': row})

@router.get('/api/platform/provision-jobs')
def jobs(request:Request,limit:int=30): admin_required(request); return service.recent_jobs(min(max(limit,1),100))


@router.get('/api/platform/tenants/{tenant_id}/access')
def tenant_access(tenant_id:str,request:Request):
    admin_required(request)
    try:
        return service.tenant_access_summary(tenant_id)
    except Exception as exc:
        raise HTTPException(400,str(exc))


@router.patch('/api/platform/tenants/{tenant_id}/access')
async def tenant_access_update(tenant_id:str,request:Request):
    admin=admin_required(request)
    data=await request.json()
    try:
        return {
            'ok':True,
            'access':service.set_tenant_user_limit(
                tenant_id,
                data.get('max_users'),
                admin['id'],
            ),
        }
    except Exception as exc:
        raise HTTPException(400,str(exc))


@router.post('/api/platform/tenants/{tenant_id}/owner-password')
async def tenant_owner_password(tenant_id:str,request:Request):
    admin=admin_required(request)
    data=await request.json()
    try:
        return service.reset_tenant_owner_password(
            tenant_id,
            data.get('password') or '',
            admin['id'],
        )
    except Exception as exc:
        raise HTTPException(400,str(exc))


@router.get('/api/platform/settings')
def platform_settings_get(request:Request):
    admin_required(request)
    return jsonable_encoder(service.get_platform_settings())


@router.put('/api/platform/settings')
async def platform_settings_put(request:Request):
    admin=admin_required(request)
    data=await request.json()
    try:
        return jsonable_encoder({'ok': True, **service.save_platform_settings(data, admin['id'])})
    except Exception as exc:
        raise HTTPException(400,str(exc))


@router.get('/api/platform/enquiries')
def platform_public_enquiries(request: Request, limit: int = 50):
    admin_required(request)
    from backend.website import auth_service
    return jsonable_encoder({'items': auth_service.list_public_enquiries(limit)})
