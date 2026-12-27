const slug=document.body.dataset.tenantSlug;
const api=(p,o={})=>fetch(`/t/${slug}${p}`,{headers:{'Content-Type':'application/json'},...o});
const esc=v=>String(v??'').replace(/[&<>"]/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m]));
const msg=(el,text,type='error')=>el.innerHTML=text?`<div class="inline-message ${type}">${esc(text)}</div>`:'';
let activeConversationId=null;
let activeConversationSource='CRM';
let activeBrainSessionIds=[];
let conversations=[];

function fmt(v){if(!v)return '';const d=new Date(v);return Number.isNaN(d.getTime())?'':d.toLocaleString(undefined,{day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'});}
function shortFmt(v){if(!v)return '';const d=new Date(v);if(Number.isNaN(d.getTime()))return '';const now=new Date();if(d.toDateString()===now.toDateString())return d.toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'});const yesterday=new Date(now);yesterday.setDate(yesterday.getDate()-1);if(d.toDateString()===yesterday.toDateString())return 'Yesterday';return d.toLocaleDateString(undefined,{day:'numeric',month:'short'});}
function initials(v){return String(v||'C').trim().split(/\s+/).slice(0,2).map(x=>x[0]||'').join('').toUpperCase()||'C';}
function statusClass(v){return String(v||'open').toLowerCase();}

async function loadConversations(selectId=null){
  const params=new URLSearchParams();
  const list=document.querySelector('#conversationList');
  const q=document.querySelector('#conversationSearch').value.trim();
  const status=document.querySelector('#conversationStatus').value;
  const source=document.querySelector('#conversationSource').value;
  if(q)params.set('q',q);if(status)params.set('status',status);
  const [crmResponse,brainResponse,statsResponse]=await Promise.all([
    source==='BRAIN'?Promise.resolve(null):api(`/api/conversations?${params.toString()}`),
    source==='CRM'?Promise.resolve(null):api(`/api/brain-conversations?${params.toString()}`),
    api('/api/conversations')
  ]);
  const [crmData,brainData,statsData]=await Promise.all([crmResponse?.json().catch(()=>({}))||{},brainResponse?.json().catch(()=>({}))||{},statsResponse?.json().catch(()=>({}))||{}]);
  if((crmResponse&&!crmResponse.ok)||(brainResponse&&!brainResponse.ok)){document.querySelector('#conversationList').innerHTML='<div class="conversation-empty">Unable to load conversations.</div>';return;}

  conversations=[...(crmData.items||[]),...(brainData.items||[])].sort((a,b)=>new Date(b.last_message_at||b.created_at)-new Date(a.last_message_at||a.created_at));
  const stats=statsData.stats||{total:conversations.length,open:0,pending:0,closed:0};
  document.querySelector('#conversationTotal').textContent=stats.total||0;
  document.querySelector('#conversationOpen').textContent=stats.open||0;
  document.querySelector('#conversationPending').textContent=stats.pending||0;
  document.querySelector('#conversationClosed').textContent=stats.closed||0;
  document.querySelector('#conversationInboxCount').textContent=conversations.length;

  document.querySelector('#conversationList').innerHTML=conversations.length?conversations.map(x=>`
    <button type="button" class="conversation-item ${String(x.id)===String(activeConversationId)&&x.source===activeConversationSource?'active':''}" data-conversation-id="${esc(x.id)}" data-source="${esc(x.source||'CRM')}">
      <span class="conversation-avatar" aria-hidden="true">${esc(initials(x.customer_name))}</span>
      <span class="conversation-item-content">
        <span class="conversation-item-top"><span class="conversation-item-name">${esc(x.customer_name)}</span><span class="conversation-item-time">${esc(shortFmt(x.last_message_at||x.created_at))}</span></span>
        <span class="conversation-item-meta"><span class="conversation-channel">${esc(x.channel||'MANUAL')}</span>${x.source==='BRAIN'&&x.session_count?`<span class="conversation-session-count">${esc(x.session_count)} session${Number(x.session_count)===1?'':'s'}</span>`:''}<span class="conversation-item-contact">${esc(x.customer_phone||x.customer_email||'No contact details')}</span></span>
        <span class="conversation-item-preview">${esc(x.last_message||'No messages yet')}</span>
        <span class="conversation-item-bottom"><span class="conversation-status ${statusClass(x.status)}">${esc(String(x.status||'open').toLowerCase())}</span></span>
      </span>
    </button>`).join(''):'<div class="conversation-empty">No conversations found.</div>';

  if(selectId){
    await openConversation(activeConversationSource,selectId);
  }else if(activeConversationId && conversations.some(x=>String(x.id)===String(activeConversationId))){
    document.querySelector(`[data-conversation-id="${activeConversationId}"][data-source="${activeConversationSource}"]`)?.classList.add('active');
  }
}

async function openConversation(source,id){
  const conv=conversations.find(x=>String(x.id)===String(id)&&x.source===source);
  if(!conv)return;
  const requestedSource=source,requestedId=String(id);
  activeConversationId=id;
  activeConversationSource=source;
  activeBrainSessionIds=isBrainSessionList(source,conv.session_ids);
  document.querySelectorAll('.conversation-item').forEach(x=>x.classList.toggle('active',x.dataset.conversationId===id&&x.dataset.source===source));
  document.querySelector('#conversationEmptyState').hidden=true;
  document.querySelector('#conversationActive').hidden=false;
  document.querySelector('#activeConversationName').textContent=conv.customer_name;
  document.querySelector('#activeConversationAvatar').textContent=initials(conv.customer_name);
  document.querySelector('#activeConversationMeta').textContent=[conv.customer_phone,conv.customer_email,conv.channel].filter(Boolean).join(' · ');
  document.querySelector('#activeConversationStatus').value=conv.status;
  const isBrain=source==='BRAIN';
  document.querySelector('#conversationShell').classList.toggle('brain-history-expanded',isBrain);
  document.querySelector('#conversationActive').classList.toggle('brain-thread',isBrain);
  document.querySelector('#brainReplyNotice').hidden=!isBrain;
  document.querySelector('#messageForm').hidden=isBrain;
  document.querySelector('#activeConversationStatus').disabled=isBrain;
  document.querySelector('#conversationMessages').innerHTML='<div class="conversation-empty">Loading messages…</div>';

  const messageParams=new URLSearchParams({limit:'250',offset:'0'});
  activeBrainSessionIds.forEach(sessionId=>messageParams.append('session_ids',sessionId));
  const r=await api(isBrain?`/api/brain-conversations/${encodeURIComponent(id)}/messages?${messageParams.toString()}`:`/api/conversations/${id}/messages`);
  let d=await r.json().catch(()=>({}));
  if(String(activeConversationId)!==requestedId||activeConversationSource!==requestedSource)return;
  if(!r.ok){document.querySelector('#conversationMessages').innerHTML=`<div class="conversation-empty">${esc(d.detail||'Unable to load messages.')}</div>`;return;}

  let messages=d.items||[];
  let historyError='';
  while(isBrain&&d.has_more){
    const olderParams=new URLSearchParams({limit:'250',offset:String(d.next_offset)});
    activeBrainSessionIds.forEach(sessionId=>olderParams.append('session_ids',sessionId));
    try{
      const olderResponse=await api(`/api/brain-conversations/${encodeURIComponent(id)}/messages?${olderParams.toString()}`);
      const olderPage=await olderResponse.json().catch(()=>({}));
      if(String(activeConversationId)!==requestedId||activeConversationSource!==requestedSource)return;
      if(!olderResponse.ok){historyError=olderPage.detail||'Unable to load the complete message history.';break;}
      messages=[...(olderPage.items||[]),...messages];
      d=olderPage;
    }catch{
      historyError='Unable to load the complete message history.';
      break;
    }
  }

  const renderMessages=items=>(items||[]).map(x=>`
    <div class="message-row ${['AGENT','ASSISTANT','AI'].includes(String(x.sender_type||'').toUpperCase())?'agent':'customer'}">
      <div class="message-bubble">
        <span class="message-sender">${esc(x.sender_name||x.sender_type)}</span>
        ${esc(x.message_text)}
        <span class="message-time">${esc(fmt(x.created_at))}</span>
      </div>
    </div>`).join('');
  const loadWarning=historyError?`<div class="conversation-history-warning">${esc(historyError)}</div>`:'';
  document.querySelector('#conversationMessages').innerHTML=messages.length?`${loadWarning}${renderMessages(messages)}`:'<div class="conversation-empty">No messages yet.</div>';
  const meta=[conv.customer_phone,conv.customer_email,conv.channel];
  if(isBrain)meta.push(`${messages.length} messages`);
  document.querySelector('#activeConversationMeta').textContent=meta.filter(Boolean).join(' · ');

  const box=document.querySelector('#conversationMessages');box.scrollTop=0;
}

function isBrainSessionList(source,sessionIds){
  return source==='BRAIN'&&Array.isArray(sessionIds)?sessionIds:[];
}

function openModal(){document.querySelector('#conversationModal').hidden=false;document.body.classList.add('modal-open');}
function closeModal(){document.querySelector('#conversationModal').hidden=true;document.body.classList.remove('modal-open');msg(document.querySelector('#conversationFormMessage'),'');document.querySelector('#conversationForm').reset();}

document.querySelector('#newConversationButton')?.addEventListener('click',openModal);
document.querySelector('#closeConversationModal').onclick=closeModal;
document.querySelector('#cancelConversation').onclick=closeModal;
document.querySelector('#conversationSearch').addEventListener('input',()=>{clearTimeout(window._convTimer);window._convTimer=setTimeout(()=>loadConversations(),220)});
document.querySelector('#conversationStatus').onchange=()=>loadConversations();
document.querySelector('#conversationSource').onchange=()=>{activeConversationId=null;activeConversationSource='CRM';document.querySelector('#conversationActive').hidden=true;document.querySelector('#conversationEmptyState').hidden=false;loadConversations();};

document.querySelector('#conversationList').onclick=e=>{
  const item=e.target.closest('[data-conversation-id]');if(item)openConversation(item.dataset.source||'CRM',item.dataset.conversationId);
};

document.querySelector('#conversationForm').onsubmit=async e=>{
  e.preventDefault();
  const body={
    customer_name:document.querySelector('#conversationName').value,
    customer_phone:document.querySelector('#conversationPhone').value,
    customer_email:document.querySelector('#conversationEmail').value,
    channel:document.querySelector('#conversationChannel').value,
    first_message:document.querySelector('#conversationFirstMessage').value
  };
  const r=await api('/api/conversations',{method:'POST',body:JSON.stringify(body)});
  const d=await r.json().catch(()=>({}));
  if(!r.ok){msg(document.querySelector('#conversationFormMessage'),d.detail||'Unable to create conversation.');return;}
  closeModal();activeConversationSource='CRM';await loadConversations(d.conversation.id);
};

document.querySelector('#messageForm').onsubmit=async e=>{
  e.preventDefault();if(!activeConversationId||activeConversationSource==='BRAIN')return;
  const input=document.querySelector('#messageText');const text=input.value.trim();if(!text)return;
  const r=await api(`/api/conversations/${activeConversationId}/messages`,{method:'POST',body:JSON.stringify({message_text:text,sender_type:'AGENT'})});
  const d=await r.json().catch(()=>({}));
  if(!r.ok){alert(d.detail||'Unable to send message.');return;}
  input.value='';await loadConversations(activeConversationId);
};

document.querySelector('#activeConversationStatus').onchange=async e=>{
  if(!activeConversationId||activeConversationSource==='BRAIN')return;
  const r=await api(`/api/conversations/${activeConversationId}/status`,{method:'PATCH',body:JSON.stringify({status:e.target.value})});
  const d=await r.json().catch(()=>({}));
  if(!r.ok){alert(d.detail||'Unable to update conversation status.');return;}
  await loadConversations(activeConversationId);
};

// Logout is handled by the shared tenant profile menu.

loadConversations();
