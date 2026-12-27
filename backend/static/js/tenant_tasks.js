const slug=document.body.dataset.tenantSlug;
const api=(p,o={})=>fetch(`/t/${slug}${p}`,{headers:{'Content-Type':'application/json'},...o});
const esc=v=>String(v??'').replace(/[&<>"]/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m]));
const msg=(el,text,type='error')=>el.innerHTML=text?`<div class="inline-message ${type}">${esc(text)}</div>`:'';

function fmtDate(v){if(!v)return '—';const d=new Date(v);return Number.isNaN(d.getTime())?'—':d.toLocaleString();}
function toLocalInput(v){if(!v)return '';const d=new Date(v);const off=d.getTimezoneOffset();return new Date(d.getTime()-off*60000).toISOString().slice(0,16);}
function prioClass(v){return String(v||'NORMAL').toLowerCase();}
function statusLabel(v){return String(v||'').replaceAll('_',' ').toLowerCase().replace(/\b\w/g,m=>m.toUpperCase());}

async function loadTasks(){
  const params=new URLSearchParams();
  const q=document.querySelector('#taskSearch').value.trim();
  const status=document.querySelector('#taskStatus').value;
  const priority=document.querySelector('#taskPriority').value;
  if(q)params.set('q',q);if(status)params.set('status',status);if(priority)params.set('priority',priority);

  const r=await api(`/api/tasks?${params}`);
  const d=await r.json().catch(()=>({}));
  if(!r.ok){document.querySelector('#taskRows').innerHTML=`<tr><td colspan="7" class="empty-row error">${esc(d.detail||'Unable to load tasks.')}</td></tr>`;return;}

  document.querySelector('#taskOpen').textContent=d.stats.open;
  document.querySelector('#taskProgress').textContent=d.stats.in_progress;
  document.querySelector('#taskOverdue').textContent=d.stats.overdue;
  document.querySelector('#taskCompleted').textContent=d.stats.completed;

  document.querySelector('#taskRows').innerHTML=d.items.length?d.items.map(x=>{
    const overdue=x.due_at&&new Date(x.due_at)<new Date()&&!['COMPLETED','CANCELLED'].includes(x.status);
    return `<tr>
      <td><span class="table-strong">${esc(x.title)}</span><small>${esc(x.description||'No description')}</small></td>
      <td><span class="table-strong">${esc(x.related_type||'—')}</span><small>${esc(x.related_id||'')}</small></td>
      <td><span class="task-priority ${prioClass(x.priority)}">${esc(statusLabel(x.priority))}</span></td>
      <td class="task-due ${overdue?'overdue':''}">${esc(fmtDate(x.due_at))}</td>
      <td><select class="row-status" data-status-id="${x.id}">
        ${['OPEN','IN_PROGRESS','COMPLETED','CANCELLED'].map(s=>`<option value="${s}" ${s===x.status?'selected':''}>${statusLabel(s)}</option>`).join('')}
      </select></td>
      <td>${esc(fmtDate(x.updated_at))}</td>
      <td class="actions-cell"><button class="row-action" data-edit="${x.id}">Edit</button></td>
    </tr>`;
  }).join(''):'<tr><td colspan="7" class="empty-row">No tasks found.</td></tr>';
}

function openModal(){document.querySelector('#taskModal').hidden=false;document.body.classList.add('modal-open');}
function closeModal(){document.querySelector('#taskModal').hidden=true;document.body.classList.remove('modal-open');msg(document.querySelector('#taskFormMessage'),'');}
function resetForm(){document.querySelector('#taskForm').reset();document.querySelector('#taskId').value='';document.querySelector('#taskFormPriority').value='NORMAL';document.querySelector('#taskFormStatus').value='OPEN';document.querySelector('#taskModalTitle').textContent='Add task';}

async function editTask(id){
  const r=await api(`/api/tasks/${id}`);if(!r.ok)return;
  const x=await r.json();
  document.querySelector('#taskId').value=x.id;
  document.querySelector('#taskTitle').value=x.title||'';
  document.querySelector('#taskDescription').value=x.description||'';
  document.querySelector('#taskRelatedType').value=x.related_type||'';
  document.querySelector('#taskRelatedId').value=x.related_id||'';
  document.querySelector('#taskFormPriority').value=x.priority||'NORMAL';
  document.querySelector('#taskFormStatus').value=x.status||'OPEN';
  document.querySelector('#taskDueAt').value=toLocalInput(x.due_at);
  document.querySelector('#taskModalTitle').textContent='Edit task';
  openModal();
}

document.querySelector('#addTaskButton').onclick=()=>{resetForm();openModal()};
document.querySelector('#closeTaskModal').onclick=closeModal;
document.querySelector('#cancelTask').onclick=closeModal;
document.querySelector('#taskRefresh').onclick=loadTasks;
document.querySelector('#taskSearch').addEventListener('input',()=>{clearTimeout(window._taskTimer);window._taskTimer=setTimeout(loadTasks,220)});
document.querySelector('#taskStatus').onchange=loadTasks;
document.querySelector('#taskPriority').onchange=loadTasks;

document.querySelector('#taskRows').onclick=async e=>{
  const id=e.target.dataset.edit;
  if(id)editTask(id);
};

document.querySelector('#taskRows').onchange=async e=>{
  const id=e.target.dataset.statusId;if(!id)return;
  const r=await api(`/api/tasks/${id}/status`,{method:'PATCH',body:JSON.stringify({status:e.target.value})});
  const d=await r.json().catch(()=>({}));
  if(!r.ok){alert(d.detail||'Unable to update task status.');}
  await loadTasks();
};

document.querySelector('#taskForm').onsubmit=async e=>{
  e.preventDefault();
  const id=document.querySelector('#taskId').value;
  const due=document.querySelector('#taskDueAt').value;
  const body={
    title:document.querySelector('#taskTitle').value,
    description:document.querySelector('#taskDescription').value,
    related_type:document.querySelector('#taskRelatedType').value,
    related_id:document.querySelector('#taskRelatedId').value||null,
    priority:document.querySelector('#taskFormPriority').value,
    status:document.querySelector('#taskFormStatus').value,
    due_at:due?new Date(due).toISOString():null
  };
  const r=await api(id?`/api/tasks/${id}`:'/api/tasks',{method:id?'PUT':'POST',body:JSON.stringify(body)});
  const d=await r.json().catch(()=>({}));
  if(!r.ok){msg(document.querySelector('#taskFormMessage'),d.detail||'Unable to save task.');return;}
  closeModal();await loadTasks();
};

if (document.querySelector('#logoutButton')) document.querySelector('#logoutButton').onclick=async()=>{const r=await api('/api/auth/logout',{method:'POST'});const d=await r.json();location.href=d.redirect};
loadTasks();