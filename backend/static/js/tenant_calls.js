const tenantSlug=document.body.dataset.tenantSlug;
const callModule=document.body.dataset.callModule||'inbound';
const canManageCalls=document.body.dataset.canManageCalls==='true';
const callsApi=(path,options={})=>fetch(`/t/${tenantSlug}${path}`,{headers:{'Content-Type':'application/json'},...options});
const callEsc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const callStatusLabel=value=>String(value||'').replaceAll('_',' ').toLowerCase().replace(/\b\w/g,char=>char.toUpperCase());
const callStatuses=['QUEUED','SCHEDULED','RINGING','CONNECTED','ON_HOLD','TRANSFERRED','COMPLETED','MISSED','NO_ANSWER','BUSY','FAILED','VOICEMAIL','CANCELLED','IN_PROGRESS'];

function callPhoneHref(value){
  const raw=String(value||'').trim(),digits=raw.replace(/\D/g,'');
  if(digits.length<7||digits.length>20)return '';
  return `tel:${raw.startsWith('+')?'+':''}${digits}`;
}
function callDate(value){if(!value)return '—';const parsed=new Date(value);return Number.isNaN(parsed.getTime())?'—':parsed.toLocaleString();}
function callDuration(value){const total=Math.max(0,Number(value)||0);if(!total)return '—';const minutes=Math.floor(total/60),seconds=total%60;return minutes?`${minutes}m ${seconds}s`:`${seconds}s`;}
function showCallMessage(element,text='',kind='error'){if(element)element.innerHTML=text?`<div class="inline-message ${kind}">${callEsc(text)}</div>`:'';}
function localDateInputNow(){const now=new Date();return new Date(now.getTime()-now.getTimezoneOffset()*60000).toISOString().slice(0,16);}
function toUtcValue(selector){const value=document.querySelector(selector)?.value;return value?new Date(value).toISOString():null;}

async function loadCalls(){
  const params=new URLSearchParams(),query=document.querySelector('#callSearch').value.trim(),status=document.querySelector('#callStatus').value;
  if(query)params.set('q',query);if(status)params.set('status',status);params.set('direction',callModule==='inbound'?'INBOUND':'OUTBOUND');
  const body=document.querySelector('#callRows');
  try{
    const response=await callsApi(`/api/calls?${params}`),data=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(data.detail||'Unable to load calls.');
    const stats=data.stats||{};
    const metrics=callModule==='inbound'?{callLive:stats.live,callMissed:stats.missed,callTransferred:stats.transferred,callCompleted:stats.completed}:{callQueued:stats.queued,callAttempts:stats.attempts,callOptedOut:stats.opted_out,callCompleted:stats.completed};
    for(const [id,value] of Object.entries(metrics)){const element=document.getElementById(id);if(element)element.textContent=value||0;}
    const items=data.items||[];
    body.innerHTML=items.length?items.map(call=>renderCallRow(call)).join(''):`<tr><td colspan="7" class="empty-row">No ${callModule} call records match these filters.</td></tr>`;
    showCallMessage(document.querySelector('#callMessage'));
  }catch(error){body.innerHTML=`<tr><td colspan="7" class="empty-row error">${callEsc(error.message||'Unable to load calls.')}</td></tr>`;}
}

async function loadVoiceProviderStatus(){
  const status=document.querySelector('#voiceProviderStatus'),description=document.querySelector('#voiceProviderDescription'),setup=document.querySelector('#voiceProviderSetup');
  if(!status)return;
  try{
    const response=await callsApi('/api/calls/provider'),provider=await response.json();
    if(!response.ok)throw new Error(provider.detail||'Provider status unavailable');
    if(provider.configured){
      status.textContent=`${provider.provider} connected${provider.trial_mode?' · Trial mode':''}`;
      description.textContent=provider.trial_mode?`Outbound trial calls use the AgentOS real estate Brain after the recipient consents. Set your number’s Voice URL to ${provider.inbound_webhook_url} and status callback to ${provider.inbound_status_url}.`:`Calls route through ${provider.provider} and the AgentOS Brain. Voice URL: ${provider.inbound_webhook_url} · Status callback: ${provider.inbound_status_url}.`;
      const vpState=document.getElementById('voiceProfileState');
      const vpSelect=document.getElementById('voiceProfileSelect');
      const vpLang=document.getElementById('voiceLanguageSelect');
      const vpDisc=document.getElementById('voiceDisclosureInput');
      const vp=provider.voice_profile||{};
      if(vpState){vpState.textContent='Provider connected';vpState.style.background='#e8f8ef';vpState.style.color='#147443';}
      if(vpSelect){vpSelect.innerHTML=`<option>${callEsc(vp.profile_name||'AgentOS Real Estate Voice AI')}</option>`;vpSelect.disabled=false;}
      if(vpLang){vpLang.innerHTML=`<option>${callEsc(vp.language||'en-AE (English / Arabic)')}</option>`;vpLang.disabled=false;}
      if(vpDisc){vpDisc.value=vp.ai_disclosure||'Voice AI discloses its identity and requests consent before assisting.';vpDisc.disabled=false;}
    }else{
      status.textContent='Telephony provider not configured';
      description.textContent='Connect your phone number under Administration → Channels & Phone Numbers or set Twilio server variables.';
      setup.hidden=false;setup.textContent=`Required settings: ${(provider.missing||[]).join(', ')}.`;
      const vpState=document.getElementById('voiceProfileState');
      if(vpState)vpState.textContent='Provider not connected';
    }
  }catch(_){status.textContent='Telephony provider status unavailable';}
}

function renderCallRow(call){
  const href=callPhoneHref(call.customer_phone),statusOptions=callStatuses.map(status=>`<option value="${status}" ${status===call.status?'selected':''}>${callStatusLabel(status)}</option>`).join('');
  const statusCell=canManageCalls?`<select class="call-outcome" data-call-status="${callEsc(call.id)}" aria-label="Status for ${callEsc(call.customer_name)}">${statusOptions}</select>`:callEsc(callStatusLabel(call.status));
  if(callModule==='inbound'){
    return `<tr>
      <td><strong class="calls-customer">${callEsc(call.customer_name)}</strong><small>${callEsc(call.customer_phone)}</small></td>
      <td>${callEsc(callDate(call.started_at))}</td>
      <td class="call-sid">${callEsc(call.call_sid||'Manual log')}</td>
      <td>${callEsc(call.routing_target||'Unassigned')}</td>
      <td>${callEsc(call.disposition||'—')}</td>
      <td>${statusCell}</td>
      <td><button class="call-action transfer-disabled" type="button" disabled title="Connect a telephony provider to transfer a live call">Transfer</button></td>
    </tr>`;
  }
  const scheduled=call.scheduled_at?callDate(call.scheduled_at):callDate(call.started_at);
  const authorized=call.dialing_authorized&&!call.opt_out&&!call.phone_suppressed;
  const retryable=['QUEUED','SCHEDULED','FAILED','NO_ANSWER','BUSY'].includes(String(call.status||'').toUpperCase());
  const attemptsRemain=Number(call.attempt_count||0)<Number(call.attempt_limit||0);
  return `<tr>
    <td><strong class="calls-customer">${callEsc(call.customer_name)}</strong><small>${callEsc(call.customer_phone)}${call.lead_reference?` · ${callEsc(call.lead_reference)}`:''}</small></td>
    <td>${callEsc(call.campaign_name||'One-to-one')}</td>
    <td>${callEsc(scheduled)}<small>${callEsc(call.phone_timezone||'Customer timezone not set')}</small></td>
    <td>${Number(call.attempt_count||0)} / ${Number(call.attempt_limit||0)}</td>
    <td><span class="call-eligibility ${authorized?'authorized':'blocked'}">${call.opt_out||call.phone_suppressed?'Do not call':authorized?'Authorized':'Not authorized'}</span></td>
    <td>${statusCell}</td>
    <td>${href&&authorized&&canManageCalls&&retryable&&attemptsRemain?`<a class="call-action" href="${callEsc(href)}" data-call-attempt="${callEsc(call.id)}" aria-label="Call ${callEsc(call.customer_name)}">☎ Call</a>`:'—'}</td>
  </tr>`;
}

function openCallModal(){
  document.querySelector('#callForm').reset();
  document.querySelector('#callFormStatus').value=callModule==='inbound'?'MISSED':'SCHEDULED';
  document.querySelector('#callDuration').value='0';
  const timeField=document.querySelector(callModule==='inbound'?'#callStartedAt':'#scheduledAt');
  if(timeField)timeField.value=localDateInputNow();
  document.querySelector('#callModalTitle').textContent=callModule==='inbound'?'Log inbound call':'Schedule outbound call';
  showCallMessage(document.querySelector('#callFormMessage'));
  document.querySelector('#callModal').hidden=false;document.body.classList.add('modal-open');
  document.querySelector('#callCustomerName').focus();
}
function closeCallModal(){document.querySelector('#callModal').hidden=true;document.body.classList.remove('modal-open');}

document.querySelector('#logCall')?.addEventListener('click',openCallModal);
document.querySelector('#closeCallModal').addEventListener('click',closeCallModal);
document.querySelector('#cancelCall').addEventListener('click',closeCallModal);
document.querySelector('#callModal').addEventListener('click',event=>{if(event.target.id==='callModal')closeCallModal();});
document.querySelector('#callRefresh').addEventListener('click',loadCalls);
document.querySelector('#callStatus').addEventListener('change',loadCalls);
document.querySelectorAll('[data-call-view]').forEach(button=>button.addEventListener('click',()=>{
  document.querySelectorAll('[data-call-view]').forEach(tab=>tab.classList.toggle('active',tab===button));
  document.querySelector('#callStatus').value=button.dataset.callView||'';
  loadCalls();
}));
document.querySelector('#callSearch').addEventListener('input',()=>{clearTimeout(window._callsSearchTimer);window._callsSearchTimer=setTimeout(loadCalls,220);});

document.querySelector('#callRows').addEventListener('change',async event=>{
  const callId=event.target.dataset.callStatus;if(!callId)return;
  const response=await callsApi(`/api/calls/${callId}/status`,{method:'PATCH',body:JSON.stringify({status:event.target.value})});
  const data=await response.json().catch(()=>({}));
  if(!response.ok)showCallMessage(document.querySelector('#callMessage'),data.detail||'Unable to update call status.');
  await loadCalls();
});

document.querySelector('#callRows').addEventListener('click',async event=>{
  const link=event.target.closest('[data-call-attempt]');
  if(!link)return;
  event.preventDefault();
  const response=await callsApi(`/api/calls/${link.dataset.callAttempt}/attempt`,{method:'POST'});
  const data=await response.json().catch(()=>({}));
  if(!response.ok){showCallMessage(document.querySelector('#callMessage'),data.detail||'This call is not eligible to dial.');return;}
  if(data.provider){
    showCallMessage(document.querySelector('#callMessage'),`${data.provider.trial_mode?'Twilio trial':'Twilio'} call started · ${data.provider.call_sid}`,'success');
    await loadCalls();
  }else if(data.tel_uri){
    window.location.href=data.tel_uri;loadCalls();
  }
});

document.querySelector('#callForm').addEventListener('submit',async event=>{
  event.preventDefault();
  const body={
    direction:callModule==='inbound'?'INBOUND':'OUTBOUND',
    status:document.querySelector('#callFormStatus').value,
    customer_name:document.querySelector('#callCustomerName').value.trim(),
    customer_phone:document.querySelector('#callCustomerPhone').value.trim(),
    duration_seconds:Number(document.querySelector('#callDuration').value||0),
    notes:document.querySelector('#callNotes').value.trim(),
  };
  if(callModule==='inbound')Object.assign(body,{
    call_sid:document.querySelector('#callSid').value.trim(),
    routing_target:document.querySelector('#routingTarget').value.trim(),
    disposition:document.querySelector('#callDisposition').value,
    started_at:toUtcValue('#callStartedAt'),ended_at:toUtcValue('#callEndedAt'),
    qa_score:document.querySelector('#callQaScore').value||null,
    retention_until:toUtcValue('#retentionUntil'),
    consent_notice_given:document.querySelector('#callConsentNotice').checked,
    recording_consent_obtained:document.querySelector('#recordingConsent').checked,
    transcript_text:document.querySelector('#callTranscript').value.trim(),
    summary:document.querySelector('#callNotes').value.trim(),
    opt_out:document.querySelector('#callOptOut').checked,
  });
  else Object.assign(body,{
    campaign_name:document.querySelector('#campaignName').value.trim(),
    lead_reference:document.querySelector('#leadReference').value.trim(),
    phone_timezone:document.querySelector('#phoneTimezone').value.trim(),
    scheduled_at:toUtcValue('#scheduledAt'),
    attempt_count:0,
    attempt_limit:Number(document.querySelector('#attemptLimit').value||3),
    dialing_authorized:document.querySelector('#dialingAuthorized').checked,
    dialing_authorization_basis:document.querySelector('#dialingAuthBasis').value,
    dialing_authorized_at:document.querySelector('#dialingAuthorized').checked?'now':null,
  });
  const response=await callsApi('/api/calls',{method:'POST',body:JSON.stringify(body)}),data=await response.json().catch(()=>({}));
  if(!response.ok){showCallMessage(document.querySelector('#callFormMessage'),data.detail||'Unable to save this call.');return;}
  closeCallModal();await loadCalls();
});

loadCalls();
loadVoiceProviderStatus();
