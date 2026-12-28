const $=(s)=>document.querySelector(s), $$=(s)=>[...document.querySelectorAll(s)];
const state={tenants:[],catalogs:null};
const fmtDate=v=>v?new Date(v).toLocaleDateString(undefined,{year:'numeric',month:'short',day:'numeric'}):'—';
const esc=s=>String(s??'').replace(/[&<>'"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const badge=s=>`<span class="badge ${String(s||'').toLowerCase()}">${esc((s||'—').replaceAll('_',' '))}</span>`;
async function api(url,opts={}){let r=await fetch(url,{headers:{'Content-Type':'application/json',...(opts.headers||{})},...opts});if(r.status===401){location='/platform/login';throw new Error('Unauthorized')}let j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.detail||'Request failed');return j}
function toast(msg,error=false){let d=document.createElement('div');d.className='toast'+(error?' error':'');d.textContent=msg;$('#toasts').appendChild(d);setTimeout(()=>d.remove(),3200)}
function switchView(name){$$('.view').forEach(v=>v.classList.remove('active'));$$('.nav-item[data-view]').forEach(v=>v.classList.toggle('active',v.dataset.view===name));$('#view-'+name).classList.add('active');let titles={dashboard:'Platform Overview',tenants:'Tenant Management',provisioning:'Database Provisioning',audit:'Audit Logs',settings:'Platform Settings'};$('#pageTitle').textContent=titles[name];$('#crumb').textContent=titles[name].replace('Platform ','');if(name==='tenants'){loadTenants();loadPlatformEnquiries();}if(name==='settings')loadPlatformEnquiries();if(name==='provisioning')loadJobs(true);if(name==='audit')loadAudit()}
$$('.nav-item[data-view]').forEach(b=>b.onclick=()=>switchView(b.dataset.view));$$('[data-open-view]').forEach(b=>b.onclick=()=>switchView(b.dataset.openView));
async function loadCatalogs(){state.catalogs=await api('/api/platform/catalogs');$('#industryFilter').innerHTML='<option value="">All industries</option>'+state.catalogs.industries.map(x=>`<option value="${x.code}">${esc(x.display_name)}</option>`).join('');$('#createIndustry').innerHTML=state.catalogs.industries.map(x=>`<option value="${x.code}">${esc(x.display_name)}</option>`).join('');$('#createPlan').innerHTML=state.catalogs.plans.map(x=>`<option value="${x.code}">${esc(x.name)}${Number(x.monthly_price)?' · $'+x.monthly_price+'/mo':''}</option>`).join('')}
async function loadStats(){let s=await api('/api/platform/stats');$('#tenantCountBadge').textContent=s.total_tenants;$('#metricGrid').innerHTML=[['Total tenants',s.total_tenants,'▦'],['Active tenants',s.active_tenants,'✓'],['Pending setup',s.pending_tenants,'◷'],['Databases ready',s.provisioned_databases,'◫'],['New this month',s.new_this_month,'↗']].map(x=>`<div class="metric-card"><div><strong>${x[1]}</strong><small>${x[0]}</small></div><div class="metric-icon">${x[2]}</div></div>`).join('')}
async function loadTenants(recent=false){let q=new URLSearchParams();if(!recent){if($('#tenantSearch').value)q.set('search',$('#tenantSearch').value);if($('#statusFilter').value)q.set('status',$('#statusFilter').value);if($('#industryFilter').value)q.set('industry',$('#industryFilter').value)}let rows=await api('/api/platform/tenants?'+q);state.tenants=rows;if(recent){$('#recentTenants').innerHTML=rows.slice(0,5).map(t=>`<div class="list-row"><div class="list-main"><div class="tenant-logo">${esc(t.business_name[0])}</div><div><b>${esc(t.business_name)}</b><small>${esc(t.industry_name)} · ${esc(t.slug)}</small></div></div>${badge(t.status)}</div>`).join('')||'<div class="empty-mini">No tenants yet.</div>';return}$('#tenantTableCount').textContent=`${rows.length} tenant${rows.length===1?'':'s'}`;$('#tenantRows').innerHTML=rows.map(t=>`<tr><td><div class="business-cell"><div class="tenant-logo">${esc(t.business_name[0])}</div><div><b>${esc(t.business_name)}</b><small>/${esc(t.slug)}</small></div></div></td><td>${esc(t.industry_name)}</td><td><b>${esc(t.owner_name)}</b><br><small>${esc(t.owner_email)}</small></td><td>${esc(t.plan_name)}</td><td>${badge(t.status)}</td><td>${badge(t.database_status)}</td><td>${fmtDate(t.created_at)}</td><td><button class="row-actions" onclick="openTenant('${t.id}')">•••</button></td></tr>`).join('')||'<tr><td colspan="8"><div class="empty-mini">No tenants match your filters.</div></td></tr>'}
async function loadJobs(full=false){let rows=await api('/api/platform/provision-jobs?limit=30');let html=rows.map(j=>`<div class="job-row"><div><b>${esc(j.business_name)}</b><small>${esc(j.job_type)} · ${fmtDate(j.created_at)}${j.message?' · '+esc(j.message):''}</small></div>${badge(j.status)}</div>`).join('')||'<div class="empty-mini">No provisioning activity yet.</div>';if(full)$('#jobsTable').innerHTML=html;else $('#recentJobs').innerHTML=html}
async function loadAudit(){let rows=await api('/api/platform/audit?limit=100');$('#auditTable').innerHTML=`<div class="table-wrap"><table class="audit-table"><thead><tr><th>Time</th><th>Admin</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead><tbody>${rows.map(a=>`<tr><td>${new Date(a.created_at).toLocaleString()}</td><td>${esc(a.admin_name||'System')}</td><td><b>${esc(a.action)}</b></td><td>${esc(a.entity_type||'—')} ${esc(a.entity_id||'')}</td><td class="code">${esc(JSON.stringify(a.details||{}))}</td></tr>`).join('')}</tbody></table></div>`}
function openCreate(){$('#tenantModal').classList.add('open');$('#tenantFormError').textContent=''};function closeCreate(){$('#tenantModal').classList.remove('open')}
['#newTenantTop','#newTenantHero','#newTenantBtn'].forEach(s=>$(s).onclick=openCreate);$$('[data-close-modal]').forEach(b=>b.onclick=closeCreate);$$('[data-close-drawer]').forEach(b=>b.onclick=()=>$('#tenantDrawer').classList.remove('open'));
$('#tenantForm').addEventListener('submit',async e=>{e.preventDefault();let fd=new FormData(e.target),data=Object.fromEntries(fd.entries());data.provision_now=fd.has('provision_now');
data.user_limit_override=data.user_limit_override?Number(data.user_limit_override):null;
if(data.provision_now && (!data.owner_password || data.owner_password.length<8)){
  $('#tenantFormError').textContent='Owner password must be at least 8 characters when provisioning now.';
  return;
}let btn=e.submitter;btn.disabled=true;btn.textContent=data.provision_now?'Creating & provisioning…':'Creating…';try{let r=await api('/api/platform/tenants',{method:'POST',body:JSON.stringify(data)});if(r.provision_error)toast('Tenant created, database provisioning needs attention',true);else toast('Tenant created successfully');e.target.reset();closeCreate();await refreshAll();}catch(err){$('#tenantFormError').textContent=err.message}finally{btn.disabled=false;btn.textContent='Create tenant'}})
window.openTenant=async function(id){
  let t=await api('/api/platform/tenants/'+id);
  let access=null;
  try{access=await api('/api/platform/tenants/'+id+'/access')}catch(e){access=null}

  const maxValue=access?.user_limit_override??'';
  const effective=access?.effective_user_limit==null?'Unlimited':access.effective_user_limit;
  const remaining=access?.remaining==null?'Unlimited':access.remaining;

  $('#drawerTitle').textContent=t.business_name;
  $('#drawerBody').innerHTML=`
    <div class="detail-section"><h4>Workspace</h4><div class="detail-grid">${detail('Tenant ID',t.id)}${detail('Slug',t.slug)}${detail('Industry',t.industry_name)}${detail('Plan',t.plan_name)}${detail('Status',t.status)}${detail('Subscription',t.subscription_status)}</div></div>
    <div class="detail-section"><h4>Owner</h4><div class="detail-grid">${detail('Name',t.owner_name)}${detail('Email',t.owner_email)}${detail('Phone',t.owner_phone)}${detail('Company email',t.company_email)}</div></div>
    <div class="detail-section"><h4>Tenant database</h4><div class="detail-grid">${detail('Status',t.database_status)}${detail('Database',t.database_name)}${detail('Host',t.database_host)}${detail('Runtime user',t.database_user)}</div></div>

    <div class="detail-section access-admin-card">
      <h4>User access policy</h4>
      <div class="access-admin-summary">
        <div><small>Active users</small><strong>${access?.active_users??'—'}</strong></div>
        <div><small>Effective limit</small><strong>${effective}</strong></div>
        <div><small>Remaining</small><strong>${remaining}</strong></div>
      </div>

      <label>Maximum active users</label>
      <div class="access-admin-controls">
        <input id="tenantMaxUsers" type="number" min="1" value="${esc(maxValue)}" placeholder="Use plan default">
        <button class="btn secondary" onclick="saveTenantUserLimit('${t.id}')">Save limit</button>
      </div>
      <div class="access-admin-note">Owner counts toward the active-user limit. Leave blank to use the subscription plan limit.</div>

      <label style="margin-top:16px;display:block">Reset tenant Owner password</label>
      <div class="access-admin-controls password">
        <input id="tenantOwnerPassword" type="password" minlength="8" placeholder="New password · minimum 8 characters">
        <button class="btn secondary" onclick="resetTenantOwnerPassword('${t.id}')">Reset password</button>
      </div>
      <div class="access-admin-note">The plaintext password is sent once to the tenant DB and hashed there. It is not stored in Master DB.</div>
    </div>

    <div class="drawer-actions">
      ${t.database_status!=='READY'?`<button class="btn primary" onclick="provisionTenant('${t.id}')">Provision database</button>`:''}
      ${t.status!=='ACTIVE'?`<button class="btn secondary" onclick="setTenantStatus('${t.id}','ACTIVE')">Activate</button>`:''}
      ${t.status==='ACTIVE'?`<button class="btn secondary" onclick="setTenantStatus('${t.id}','SUSPENDED')">Suspend</button>`:''}
    </div>`;

  $('#tenantDrawer').classList.add('open')
}
function detail(k,v){return `<div class="detail-item"><small>${k}</small><b>${esc(v||'—')}</b></div>`}
window.provisionTenant=async function(id){try{toast('Provisioning tenant database…');await api('/api/platform/tenants/'+id+'/provision',{method:'POST'});toast('Database provisioned successfully');await openTenant(id);await refreshAll()}catch(e){toast(e.message,true)}}
window.setTenantStatus=async function(id,status){try{await api('/api/platform/tenants/'+id+'/status',{method:'POST',body:JSON.stringify({status})});toast('Tenant status updated');await openTenant(id);await refreshAll()}catch(e){toast(e.message,true)}}
$('#tenantSearch').addEventListener('input',()=>{clearTimeout(window._ts);window._ts=setTimeout(()=>loadTenants(),250)});$('#statusFilter').onchange=loadTenants;$('#industryFilter').onchange=loadTenants;
$('#logoutBtn').onclick=async()=>{await api('/api/platform/logout',{method:'POST'});location='/platform/login'};
async function refreshAll(){await Promise.all([loadStats(),loadTenants(true),loadJobs(false)]);if($('#view-tenants').classList.contains('active'))await loadTenants()}
(async()=>{await loadCatalogs();await refreshAll()})();

window.saveTenantUserLimit=async function(id){
  try{
    const value=$('#tenantMaxUsers').value.trim();
    await api('/api/platform/tenants/'+id+'/access',{
      method:'PATCH',
      body:JSON.stringify({max_users:value===''?null:Number(value)})
    });
    toast('Tenant user limit updated');
    await openTenant(id);
  }catch(e){toast(e.message,true)}
}

window.resetTenantOwnerPassword=async function(id){
  try{
    const password=$('#tenantOwnerPassword').value;
    if(!password || password.length<8){
      toast('Owner password must be at least 8 characters',true);
      return;
    }
    await api('/api/platform/tenants/'+id+'/owner-password',{
      method:'POST',
      body:JSON.stringify({password})
    });
    toast('Tenant Owner password reset successfully');
    $('#tenantOwnerPassword').value='';
  }catch(e){toast(e.message,true)}
}

async function loadPlatformSettings(){
  try{
    const d=await api('/api/platform/settings');
    const s=d.settings||{};
    if($('#psPlatformName'))$('#psPlatformName').value=s.platform_name||'AgentOS';
    if($('#psSupportEmail'))$('#psSupportEmail').value=s.support_email||'support@agentos.com';
    if($('#psCountry'))$('#psCountry').value=s.default_country||'UAE';
    if($('#psTimezone'))$('#psTimezone').value=s.default_timezone||'Asia/Dubai';
    if($('#psAiProvider'))$('#psAiProvider').value=s.default_ai_provider||'gemini';
    if($('#psAiModel'))$('#psAiModel').value=s.default_ai_model||'gemini-2.5-flash';
    if($('#psCallStart'))$('#psCallStart').value=s.default_calling_window_start||'09:00';
    if($('#psCallEnd'))$('#psCallEnd').value=s.default_calling_window_end||'18:00';
    if($('#psSignupMode'))$('#psSignupMode').value=s.self_serve_signup_mode||'instant';
    if($('#psDncr'))$('#psDncr').checked=s.dncr_enforcement_enabled!==false;
    if($('#psByon'))$('#psByon').checked=s.byon_onboarding_enabled!==false;
    const rows=d.channels||[];
    const tbody=$('#platformChannelsRows');
    if(tbody){
      tbody.innerHTML=rows.length?rows.map(c=>`<tr><td><b>${c.business_name||c.slug}</b><br><small>/t/${c.slug}</small></td><td>${c.channel_type}</td><td>${c.provider}</td><td>${c.phone_number||'—'}</td><td><span class="pill ${String(c.status||'').toLowerCase()}">${c.status}</span></td><td>${c.updated_at?new Date(c.updated_at).toLocaleString():'—'}</td></tr>`).join(''):'<tr><td colspan="6" style="text-align:center;padding:24px;color:#687b91">No tenant BYON channels configured yet. Configure them inside any tenant workspace under Administration → Channels &amp; Phones.</td></tr>';
    }
    await loadPlatformEnquiries();
  }catch(e){/* ignore on initial load */}
}

state.enquiries=[];
function renderPlatformEnquiries(filterType=''){
  const bodies=$$('[data-enquiries-rows]');
  if(!bodies.length)return;
  const rows=filterType?state.enquiries.filter(x=>String(x.enquiry_type||'').toLowerCase()===filterType):state.enquiries;
  const html=rows.length?rows.map(x=>{
    const t=String(x.enquiry_type||'demo').toLowerCase();
    const label=t==='early_bird'?'EARLY BIRD':t.replaceAll('_',' ').toUpperCase();
    const interestCell=x.interest?`<b>${esc(x.interest)}</b>${x.message?`<br><small>${esc(x.message)}</small>`:''}`:(x.message?`<small>${esc(x.message)}</small>`:'—');
    return `<tr><td><span class="badge ${t==='early_bird'?'active':'pending'}">${esc(label)}</span></td><td><b>${esc(x.full_name)}</b><br><small>${esc(x.email)}</small></td><td>${esc(x.company_name||'—')}</td><td>${esc(x.industry||'—')}</td><td>${interestCell}</td><td>${esc(x.phone||'—')}</td><td>${x.created_at?new Date(x.created_at).toLocaleString():'—'}</td></tr>`;
  }).join(''):'<tr><td colspan="7" style="text-align:center;padding:24px;color:#687b91">No matching enquiries yet.</td></tr>';
  bodies.forEach(b=>{b.innerHTML=html});
}
async function loadPlatformEnquiries(){
  if(!$$('[data-enquiries-rows]').length)return;
  const eq=await api('/api/platform/enquiries?limit=200').catch(()=>({items:[]}));
  state.enquiries=eq.items||[];
  const current=document.querySelector('[data-enquiries-filter]')?.value||'';
  renderPlatformEnquiries(current);
}
$$('[data-enquiries-filter]').forEach(sel=>{
  sel.addEventListener('change',e=>{
    const val=e.target.value;
    $$('[data-enquiries-filter]').forEach(o=>{if(o!==e.target)o.value=val});
    renderPlatformEnquiries(val);
  });
});

$('#platformSettingsForm')?.addEventListener('submit',async e=>{
  e.preventDefault();
  try{
    await api('/api/platform/settings',{method:'PUT',body:JSON.stringify({
      platform_name:$('#psPlatformName').value.trim(),
      support_email:$('#psSupportEmail').value.trim(),
      default_country:$('#psCountry').value.trim(),
      default_timezone:$('#psTimezone').value.trim(),
      default_ai_provider:$('#psAiProvider').value,
      default_ai_model:$('#psAiModel').value.trim(),
      default_calling_window_start:$('#psCallStart').value,
      default_calling_window_end:$('#psCallEnd').value,
      self_serve_signup_mode:$('#psSignupMode')?$('#psSignupMode').value:'instant',
      dncr_enforcement_enabled:$('#psDncr').checked,
      byon_onboarding_enabled:$('#psByon').checked,
    })});
    toast('Platform settings saved');
    await loadPlatformSettings();
  }catch(err){toast(err.message,true)}
});
loadPlatformSettings();
