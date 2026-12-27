const recordingSlug=document.body.dataset.tenantSlug;
const canManageRecordings=document.body.dataset.canManageRecordings==='true';
const recordingApi=(path,options={})=>fetch(`/t/${recordingSlug}${path}`,{headers:{'Content-Type':'application/json'},...options});
const recEsc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
let selectedRecordingId='';
function recDate(value){if(!value)return '—';const date=new Date(value);return Number.isNaN(date.getTime())?'—':date.toLocaleString();}
function recTime(seconds){const total=Math.max(0,Math.floor(Number(seconds)||0));return `${Math.floor(total/60)}:${String(total%60).padStart(2,'0')}`;}
function recMessage(text='',kind='error'){const target=document.querySelector('#recordingMessage');target.innerHTML=text?`<div class="inline-message ${kind}">${recEsc(text)}</div>`:'';}

async function loadRecordings(){
  const params=new URLSearchParams(),query=document.querySelector('#recordingSearch').value.trim();
  if(query)params.set('q',query);
  const tbody=document.querySelector('#recordingRows');
  try{
    const response=await recordingApi(`/api/call-recordings?${params}`),data=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(data.detail||'Unable to load call records.');
    const items=data.items||[];
    document.querySelector('#recordingTotal').textContent=items.length;
    document.querySelector('#transcriptTotal').textContent=items.filter(x=>x.has_transcript).length;
    document.querySelector('#audioTotal').textContent=items.filter(x=>x.has_recording).length;
    document.querySelector('#consentTotal').textContent=items.filter(x=>x.consent_notice_given&&x.recording_consent_obtained).length;
    tbody.innerHTML=items.length?items.map(item=>`<tr>
      <td><strong class="calls-customer">${recEsc(item.customer_name)}</strong><small>${recEsc(item.direction)} · ${recEsc(item.call_sid||'Call record')}</small></td>
      <td>${recEsc(recDate(item.started_at))}</td>
      <td class="calls-notes" title="${recEsc(item.summary||'')}">${recEsc(item.summary||'Transcript available')}</td>
      <td>${item.qa_score==null?'—':`${recEsc(item.qa_score)} / 100`}</td>
      <td><span class="call-eligibility ${item.consent_notice_given&&item.recording_consent_obtained?'authorized':'blocked'}">${item.consent_notice_given&&item.recording_consent_obtained?'Consent confirmed':item.consent_notice_given?'Notice only':'Not confirmed'}</span></td>
      <td>${recEsc(recDate(item.retention_until))}</td>
      <td><button class="call-action" type="button" data-review-recording="${recEsc(item.id)}">Review</button></td>
    </tr>`).join(''):'<tr><td colspan="7" class="empty-row">No permitted transcripts or recordings are available.</td></tr>';
    recMessage();
  }catch(error){tbody.innerHTML=`<tr><td colspan="7" class="empty-row error">${recEsc(error.message||'Unable to load call records.')}</td></tr>`;}
}

function renderSegments(segments){
  if(!Array.isArray(segments)||!segments.length)return '';
  return `<ol class="transcript-segments">${segments.map(segment=>`<li><time>${recEsc(recTime(segment.start))}</time><span><b>${recEsc(segment.speaker||'Speaker')}</b>${recEsc(segment.text||'')}</span></li>`).join('')}</ol>`;
}
async function reviewRecording(id){
  selectedRecordingId=id;
  const body=document.querySelector('#recordingDetailBody');
  body.innerHTML='<p class="recording-loading">Loading permitted call details…</p>';
  document.querySelector('#recordingModal').hidden=false;document.body.classList.add('modal-open');
  const response=await recordingApi(`/api/call-recordings/${encodeURIComponent(id)}`),item=await response.json().catch(()=>({}));
  if(!response.ok){body.innerHTML=`<div class="inline-message error">${recEsc(item.detail||'Unable to open call details.')}</div>`;return;}
  document.querySelector('#recordingDetailTitle').textContent=`${item.customer_name||'Call'} · ${String(item.direction||'').toLowerCase()}`;
  const segments=renderSegments(item.transcript_segments);
  body.innerHTML=`<div class="recording-meta-grid"><div><span>Call reference</span><strong>${recEsc(item.call_sid||item.id)}</strong></div><div><span>Started</span><strong>${recEsc(recDate(item.started_at))}</strong></div><div><span>Duration</span><strong>${recEsc(item.duration_seconds||0)} sec</strong></div><div><span>Disposition</span><strong>${recEsc(item.disposition||'—')}</strong></div><div><span>Quality score</span><strong>${item.qa_score==null?'Not reviewed':`${recEsc(item.qa_score)} / 100`}</strong></div><div><span>Retention date</span><strong>${recEsc(recDate(item.retention_until))}</strong></div></div>
    <section class="recording-media-state"><b>${item.has_recording?'Audio recording available':'No recording file'}</b><span>${item.has_recording?'Audio is streamed securely from AgentOS local storage or Twilio after your access is checked.':'This call has no saved audio recording.'}</span>${item.has_recording?`<audio controls preload="none" src="/t/${recordingSlug}/api/call-recordings/${encodeURIComponent(id)}/audio">Your browser does not support audio playback.</audio>`:''}</section>
    <section class="recording-transcript"><h3>Transcript</h3>${segments||`<pre>${recEsc(item.transcript_text||'No transcript text is available.')}</pre>`}</section>
    <section class="recording-summary"><h3>Call summary</h3><p>${recEsc(item.summary||'No summary is available.')}</p></section>
    <p class="recording-access-note">Opening this record was added to the protected access log.</p>`;
}
function closeRecording(){document.querySelector('#recordingModal').hidden=true;document.body.classList.remove('modal-open');selectedRecordingId='';}

document.querySelector('#recordingRows').addEventListener('click',event=>{const button=event.target.closest('[data-review-recording]');if(button)reviewRecording(button.dataset.reviewRecording);});
document.querySelector('#recordingSearch').addEventListener('input',()=>{clearTimeout(window._recordingSearchTimer);window._recordingSearchTimer=setTimeout(loadRecordings,250);});
document.querySelector('#recordingRefresh').addEventListener('click',loadRecordings);
document.querySelector('#closeRecordingModal').addEventListener('click',closeRecording);
document.querySelector('#closeRecordingButton').addEventListener('click',closeRecording);
document.querySelector('#recordingModal').addEventListener('click',event=>{if(event.target.id==='recordingModal')closeRecording();});
document.querySelector('#redactRecording')?.addEventListener('click',async()=>{
  if(!selectedRecordingId||!window.confirm('Redact this call record? The saved transcript, summary and media pointers will be removed.'))return;
  const response=await recordingApi(`/api/call-recordings/${encodeURIComponent(selectedRecordingId)}/redact`,{method:'PATCH'});
  const data=await response.json().catch(()=>({}));
  if(!response.ok){const target=document.querySelector('#recordingDetailBody');target.insertAdjacentHTML('afterbegin',`<div class="inline-message error">${recEsc(data.detail||'Unable to redact call record.')}</div>`);return;}
  closeRecording();await loadRecordings();
});

loadRecordings();
