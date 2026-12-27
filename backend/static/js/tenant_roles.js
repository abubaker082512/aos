const slug=document.body.dataset.tenantSlug;
const api=(p,o={})=>fetch(`/t/${slug}${p}`,{headers:{'Content-Type':'application/json'},...o});
const esc=v=>String(v??'').replace(/[&<>"]/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m]));
const msg=(el,text,type='error')=>el.innerHTML=text?`<div class="inline-message ${type}">${esc(text)}</div>`:'';
let roles=[],permissions=[],editingRole=null;

function renderRoles(){
  document.querySelector('#roleCards').innerHTML=roles.map(r=>`
    <article class="role-card ${r.is_system?'system':''}">
      <div class="role-card-head"><div><h3>${esc(r.name)}</h3><span class="role-pill">${esc(r.code)}</span></div>${r.is_system?'<span class="system-tag">System role</span>':''}</div>
      <p>${esc(r.description||'No description')}</p>
      <div class="role-meta"><span>${r.permission_count} permissions</span><span>${r.user_count} active users</span></div>
      <div class="role-card-actions">${r.is_system?'':'<button class="btn btn-secondary compact" data-edit-role="'+r.id+'">Edit role</button>'}</div>
    </article>
  `).join('');
}

function groupPermissions(selected=[]){
  const groups={};
  for(const p of permissions)(groups[p.module]??=[]).push(p);
  document.querySelector('#permissionGroups').innerHTML=Object.entries(groups).map(([module,items])=>`
    <div class="permission-group">
      <h4>${esc(module)}</h4>
      <div class="permission-options">
        ${items.map(p=>`
          <label class="permission-option">
            <input type="checkbox" value="${esc(p.code)}" ${selected.includes(p.code)?'checked':''}>
            <span><b>${esc(p.name)}</b><small>${esc(p.description||p.code)}</small></span>
          </label>
        `).join('')}
      </div>
    </div>
  `).join('');
}

async function load(){
  let [rr,pr]=await Promise.all([api('/api/roles'),api('/api/permissions')]);
  roles=await rr.json();permissions=await pr.json();
  renderRoles();
}

function openModal(role=null){
  editingRole=role;
  document.querySelector('#roleForm').reset();
  document.querySelector('#roleId').value=role?.id||'';
  document.querySelector('#roleModalTitle').textContent=role?'Edit role':'Create role';
  document.querySelector('#roleName').value=role?.name||'';
  document.querySelector('#roleCode').value=role?.code||'';
  document.querySelector('#roleCode').disabled=!!role;
  document.querySelector('#roleDescription').value=role?.description||'';
  groupPermissions(role?.permissions||[]);
  msg(document.querySelector('#roleFormMessage'),'');
  document.querySelector('#roleModal').hidden=false;document.body.classList.add('modal-open');
}
function closeModal(){document.querySelector('#roleModal').hidden=true;document.body.classList.remove('modal-open')}

document.querySelector('#addRoleButton').onclick=()=>openModal();
document.querySelector('#closeRoleModal').onclick=closeModal;
document.querySelector('#cancelRole').onclick=closeModal;
document.querySelector('#roleCards').onclick=async e=>{
  const id=e.target.dataset.editRole;if(!id)return;
  const r=await api(`/api/roles/${id}`);const d=await r.json().catch(()=>({}));
  if(!r.ok)return;openModal(d);
};

document.querySelector('#roleForm').onsubmit=async e=>{
  e.preventDefault();
  const id=document.querySelector('#roleId').value;
  const selected=[...document.querySelectorAll('#permissionGroups input:checked')].map(x=>x.value);
  const body={
    name:document.querySelector('#roleName').value,
    code:document.querySelector('#roleCode').value,
    description:document.querySelector('#roleDescription').value,
    permissions:selected
  };
  const r=await api(id?`/api/roles/${id}`:'/api/roles',{method:id?'PUT':'POST',body:JSON.stringify(body)});
  const d=await r.json().catch(()=>({}));
  if(!r.ok){msg(document.querySelector('#roleFormMessage'),d.detail||'Unable to save role.');return}
  closeModal();await load();
};

if (document.querySelector('#logoutButton')) document.querySelector('#logoutButton').onclick=async()=>{const r=await api('/api/auth/logout',{method:'POST'});const d=await r.json();location.href=d.redirect};
load();