const slug=document.body.dataset.tenantSlug;
const api=(p,o={})=>fetch(`/t/${slug}${p}`,{headers:{'Content-Type':'application/json'},...o});
const esc=v=>String(v??'').replace(/[&<>"]/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m]));
const msg=(el,text,type='error')=>el.innerHTML=text?`<div class="inline-message ${type}">${esc(text)}</div>`:'';
let users=[],roles=[],summary={};

function fmtDate(v){if(!v)return '—';return new Date(v).toLocaleDateString()}
function initials(name){return String(name||'U').split(/\s+/).filter(Boolean).slice(0,2).map(x=>x[0].toUpperCase()).join('')}
function usableRoles(){return roles.filter(r=>r.code!=='OWNER'&&r.status==='ACTIVE')}

function renderQuota(){
  document.querySelector('#accessUsed').textContent=summary.active_users??0;
  document.querySelector('#accessLimit').textContent=summary.user_limit==null?'∞':summary.user_limit;
  document.querySelector('#accessRemaining').textContent=summary.remaining==null?'∞':summary.remaining;
  let pct=0;if(summary.user_limit!=null&&Number(summary.user_limit)>0)pct=Math.min(100,Math.round((Number(summary.active_users||0)/Number(summary.user_limit))*100));
  document.querySelector('#quotaBar').style.width=`${pct}%`;
  document.querySelector('#quotaLabel').textContent=summary.user_limit==null?`${summary.active_users||0} active · unlimited`:`${summary.active_users||0} of ${summary.user_limit} used`;
}

function filteredUsers(){
  const q=document.querySelector('#userSearch').value.trim().toLowerCase();
  const role=document.querySelector('#userRoleFilter').value;
  const status=document.querySelector('#userStatusFilter').value;
  return users.filter(u=>{
    const matchQ=!q||`${u.full_name||''} ${u.email||''}`.toLowerCase().includes(q);
    const matchRole=!role||(u.role_code||u.role)===role;
    const matchStatus=!status||u.status===status;
    return matchQ&&matchRole&&matchStatus;
  });
}

function renderDirectory(){
  const list=filteredUsers();
  document.querySelector('#directoryCount').textContent=list.length;
  document.querySelector('#userDirectory').innerHTML=list.length?list.map(u=>`
    <article class="user-directory-card">
      <div class="user-person"><div class="user-initial">${esc(initials(u.full_name))}</div><div><strong>${esc(u.full_name)}</strong><small>${esc(u.email)}</small></div></div>
      <div><span class="user-field-label">Role</span><span class="role-pill">${esc(u.role_name||u.role_code||u.role)}</span></div>
      <div><span class="user-field-label">Status</span><span class="user-status ${String(u.status||'').toLowerCase()}">${esc(u.status)}</span></div>
      <div><span class="user-field-label">Created</span><span class="user-field-value">${esc(fmtDate(u.created_at))}</span></div>
      <div class="user-actions">${u.role_code==='OWNER'?'<span class="platform-managed">Platform managed</span>':`<button class="user-action-btn" data-edit-user="${u.id}">Edit</button><button class="user-action-btn" data-reset-user="${u.id}">Password</button>`}</div>
    </article>
  `).join(''):'<div class="empty-row">No users match the selected filters.</div>';
}

async function loadUsers(){
  const r=await api('/api/users');const d=await r.json().catch(()=>({}));
  if(!r.ok){msg(document.querySelector('#userMessage'),d.detail||'Unable to load users.');return}
  users=d.items||[];roles=d.roles||[];summary=d.summary||{};
  renderQuota();
  document.querySelector('#userRole').innerHTML=usableRoles().map(r=>`<option value="${r.id}">${esc(r.name)}</option>`).join('');
  if(document.querySelector('#inviteRole'))document.querySelector('#inviteRole').innerHTML=usableRoles().map(r=>`<option value="${r.id}">${esc(r.name)}</option>`).join('');
  document.querySelector('#userRoleFilter').innerHTML='<option value="">All roles</option>'+roles.map(r=>`<option value="${esc(r.code)}">${esc(r.name)}</option>`).join('');
  document.querySelector('#addUserButton').disabled=summary.remaining===0;
  if(document.querySelector('#inviteUserButton'))document.querySelector('#inviteUserButton').disabled=summary.remaining===0;
  renderDirectory();
}

function openUserModal(user=null){
  document.querySelector('#userForm').reset();document.querySelector('#editUserId').value=user?.id||'';
  document.querySelector('#userModalTitle').textContent=user?'Edit team member':'Create team member';
  document.querySelector('#userFullName').value=user?.full_name||'';document.querySelector('#userEmail').value=user?.email||'';document.querySelector('#userEmail').disabled=!!user;
  document.querySelector('#userRole').value=user?.role_id||usableRoles()[0]?.id||'';document.querySelector('#userStatus').value=user?.status||'ACTIVE';
  document.querySelector('#passwordField').hidden=!!user;document.querySelector('#userPassword').required=!user;msg(document.querySelector('#userFormMessage'),'');
  document.querySelector('#userModal').hidden=false;document.body.classList.add('modal-open');
}
function closeUserModal(){document.querySelector('#userModal').hidden=true;document.body.classList.remove('modal-open')}

document.querySelector('#addUserButton').onclick=()=>openUserModal();
document.querySelector('#closeUserModal').onclick=closeUserModal;document.querySelector('#cancelUser').onclick=closeUserModal;
document.querySelector('#userSearch').addEventListener('input',renderDirectory);
document.querySelector('#userRoleFilter').onchange=renderDirectory;document.querySelector('#userStatusFilter').onchange=renderDirectory;
document.querySelector('#clearUserFilters').onclick=()=>{document.querySelector('#userSearch').value='';document.querySelector('#userRoleFilter').value='';document.querySelector('#userStatusFilter').value='';renderDirectory()};

document.querySelector('#userDirectory').onclick=e=>{
  const edit=e.target.dataset.editUser,reset=e.target.dataset.resetUser;
  if(edit){const u=users.find(x=>String(x.id)===String(edit));if(u)openUserModal(u)}
  if(reset){document.querySelector('#passwordUserId').value=reset;document.querySelector('#newUserPassword').value='';msg(document.querySelector('#passwordFormMessage'),'');document.querySelector('#passwordModal').hidden=false;document.body.classList.add('modal-open')}
};

document.querySelector('#userForm').onsubmit=async e=>{
  e.preventDefault();const id=document.querySelector('#editUserId').value;
  const body={full_name:document.querySelector('#userFullName').value,role_id:document.querySelector('#userRole').value,status:document.querySelector('#userStatus').value};
  if(!id){body.email=document.querySelector('#userEmail').value;body.password=document.querySelector('#userPassword').value}
  const r=await api(id?`/api/users/${id}`:'/api/users',{method:id?'PUT':'POST',body:JSON.stringify(body)});const d=await r.json().catch(()=>({}));
  if(!r.ok){msg(document.querySelector('#userFormMessage'),d.detail||'Unable to save user.');return}closeUserModal();await loadUsers();
};

function closePasswordModal(){document.querySelector('#passwordModal').hidden=true;document.body.classList.remove('modal-open')}
document.querySelector('#closePasswordModal').onclick=closePasswordModal;document.querySelector('#cancelPassword').onclick=closePasswordModal;
document.querySelector('#passwordForm').onsubmit=async e=>{e.preventDefault();const id=document.querySelector('#passwordUserId').value,password=document.querySelector('#newUserPassword').value;const r=await api(`/api/users/${id}/reset-password`,{method:'POST',body:JSON.stringify({password})});const d=await r.json().catch(()=>({}));if(!r.ok){msg(document.querySelector('#passwordFormMessage'),d.detail||'Unable to reset password.');return}closePasswordModal()};
if (document.querySelector('#logoutButton')) document.querySelector('#logoutButton').onclick=async()=>{const r=await api('/api/auth/logout',{method:'POST'});const d=await r.json();location.href=d.redirect};

const inviteModal=document.querySelector('#inviteModal');
if(inviteModal){
  const closeInv=()=>{inviteModal.hidden=true;document.body.classList.remove('modal-open')};
  document.querySelector('#inviteUserButton')?.addEventListener('click',()=>{
    document.querySelector('#inviteForm').reset();
    document.querySelector('#inviteResultBox').hidden=true;
    msg(document.querySelector('#inviteFormMessage'),'');
    inviteModal.hidden=false;document.body.classList.add('modal-open');
  });
  document.querySelector('#closeInviteModal')?.addEventListener('click',closeInv);
  document.querySelector('#cancelInvite')?.addEventListener('click',closeInv);
  document.querySelector('#inviteForm')?.addEventListener('submit',async e=>{
    e.preventDefault();
    msg(document.querySelector('#inviteFormMessage'),'');
    const r=await api('/api/users/invite',{method:'POST',body:JSON.stringify({
      full_name:document.querySelector('#inviteFullName').value.trim(),
      email:document.querySelector('#inviteEmail').value.trim(),
      role_id:document.querySelector('#inviteRole').value,
    })});
    const d=await r.json().catch(()=>({}));
    if(!r.ok){msg(document.querySelector('#inviteFormMessage'),d.detail||'Unable to create invite link.');return}
    document.querySelector('#inviteLinkOutput').value=d.invite_url||'';
    document.querySelector('#inviteResultBox').hidden=false;
  });
  document.querySelector('#copyInviteLinkBtn')?.addEventListener('click',async()=>{
    const inp=document.querySelector('#inviteLinkOutput');
    try{await navigator.clipboard.writeText(inp.value);msg(document.querySelector('#inviteFormMessage'),'Invite link copied to clipboard!','success')}
    catch{inp.select();document.execCommand('copy');msg(document.querySelector('#inviteFormMessage'),'Invite link copied!','success')}
  });
}

loadUsers();