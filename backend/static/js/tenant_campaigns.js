(() => {
  const root = document.body;
  const slug = root.dataset.tenantSlug;
  const canManage = root.dataset.canManage === 'true';
  const canDeleteAudiences = root.dataset.canDeleteAudiences === 'true';
  const canApprove = root.dataset.canApprove === 'true';
  const canSubmit = root.dataset.canSubmit === 'true';
  const canViewLeads = root.dataset.canViewLeads === 'true';
  const endpoint = `/t/${encodeURIComponent(slug)}/api/campaigns`;
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const currency = (v) => Number(v || 0).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const date = (v) => v ? new Date(v).toLocaleString() : '—';
  const show = (id) => { $(id).hidden = false; document.body.classList.add('modal-open'); };
  const hide = (id) => { $(id).hidden = true; if(![...document.querySelectorAll('.modal-backdrop')].some(modal=>!modal.hidden))document.body.classList.remove('modal-open'); };
  const message = (id, text, kind='error') => { const el=$(id); el.hidden=false; el.className=`inline-message ${kind}`; el.textContent=text; };
  function initMultiPicker(selectId, chipsId) {
    const select=$(selectId), chips=$(chipsId), selected=new Map();
    let prompt=select.options[0]?.textContent||'';
    const render=()=>{chips.innerHTML=[...selected].map(([value,label])=>`<button type="button" class="multi-picker-chip" data-remove-value="${esc(value)}" aria-label="Remove ${esc(label)}">${esc(label)} <span aria-hidden="true">&times;</span></button>`).join('');select.options[0].textContent=selected.size?'Add another…':prompt;select.closest('.multi-picker-control').classList.toggle('has-values',selected.size>0);};
    select.addEventListener('change',()=>{const option=select.selectedOptions[0];if(option&&option.value){selected.set(option.value,option.textContent.trim());render();select.value='';select.dispatchEvent(new Event('multi-picker-change',{bubbles:true}));}});
    chips.addEventListener('click',event=>{const button=event.target.closest('[data-remove-value]');if(!button)return;selected.delete(button.dataset.removeValue);render();select.dispatchEvent(new Event('multi-picker-change',{bubbles:true}));});
    return {values:()=>[...selected.keys()],setOptions:(placeholder,items,key,label)=>{select.innerHTML=placeholder+(items||[]).map(item=>`<option value="${esc(item[key])}">${esc(typeof label==='function'?label(item):(item[label]||item[key]))}</option>`).join('');prompt=select.options[0]?.textContent||'';for(const value of [...selected.keys()])if(!(items||[]).some(item=>String(item[key])===String(value)))selected.delete(value);render();},clear:()=>{selected.clear();render();select.value='';}};
  }
  const audiencePickers={stage:initMultiPicker('audienceStage','audienceStageSelections'),purpose:initMultiPicker('audiencePurpose','audiencePurposeSelections'),area:initMultiPicker('audienceArea','audienceAreaSelections'),property_type:initMultiPicker('audiencePropertyType','audiencePropertyTypeSelections'),assigned_to:initMultiPicker('audienceAgent','audienceAgentSelections')};
  const campaignAudiencePicker=initMultiPicker('campaignAudience','campaignAudienceSelections');
  const leadFilters=form=>({stage_code:audiencePickers.stage.values(),purpose:audiencePickers.purpose.values(),preferred_area:audiencePickers.area.values(),property_type:audiencePickers.property_type.values(),assigned_to:audiencePickers.assigned_to.values(),q:form.get('q')||''});
  const api = async (url, options={}) => {
    const response = await fetch(url, {credentials:'same-origin', ...options, headers:{'Content-Type':'application/json', ...(options.headers||{})}});
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || 'The request could not be completed.');
    return data;
  };
  let campaigns = [], loadGeneration = 0;
  async function load() {
    const generation=++loadGeneration;
    const params = new URLSearchParams();
    if ($('campaignSearch').value.trim()) params.set('q', $('campaignSearch').value.trim());
    if ($('campaignStatus').value) params.set('status', $('campaignStatus').value);
    if ($('campaignChannel').value) params.set('channel', $('campaignChannel').value);
    const results=await Promise.allSettled([
      api(`${endpoint}?${params}`),api(`${endpoint}/audiences`),api(`${endpoint}/outbound`)
    ]);
    if(generation!==loadGeneration)return;
    const [campaignResult,audienceResult,outboundResult]=results;
    const errors=[];
    if(campaignResult.status==='fulfilled'){
      const data=campaignResult.value;campaigns=data.items||[];
      const stats=data.stats||{};
      $('statTotal').textContent=stats.total||0;$('statActive').textContent=stats.active||0;
      $('statScheduled').textContent=stats.scheduled||0;$('statPending').textContent=stats.pending_approval||0;
      $('statCompleted').textContent=stats.completed||0;$('statCost').textContent=currency(stats.actual_cost);
      if($('pendingReviewCount'))$('pendingReviewCount').textContent=stats.pending_approval||0;
      renderCampaigns();
    }else{
      errors.push(`Campaigns: ${campaignResult.reason?.message||'Could not load campaigns.'}`);
      $('campaignRows').innerHTML=`<tr><td colspan="8" class="empty-row">${esc(campaignResult.reason?.message||'Campaigns could not be loaded. Refresh to try again.')}</td></tr>`;
    }
    if(audienceResult.status==='fulfilled'){
      const items=audienceResult.value.items||[];renderAudiences(items);
      campaignAudiencePicker.setOptions('<option value="">Choose an audience</option>',items,'id',a=>`${a.name} · ${a.contacts} matches`);
    }else{
      errors.push(`Audiences: ${audienceResult.reason?.message||'Could not load audiences.'}`);
      campaignAudiencePicker.setOptions('<option value="">Choose an audience</option>',[],'id','name');
      $('audienceRows').innerHTML=`<tr><td colspan="7" class="empty-row">${esc(audienceResult.reason?.message||'Audiences could not be loaded. Refresh to try again.')}</td></tr>`;
    }
    if(outboundResult.status==='fulfilled')renderOutbound(outboundResult.value.items||[]);
    else{
      errors.push(`Outbound messages: ${outboundResult.reason?.message||'Could not load outbound messages.'}`);
      $('outboundRows').innerHTML=`<tr><td colspan="7" class="empty-row">${esc(outboundResult.reason?.message||'Outbound messages could not be loaded. Refresh to try again.')}</td></tr>`;
    }
    if(errors.length)message('campaignMessage',errors.join(' '));
    else if($('campaignMessage').classList.contains('error'))$('campaignMessage').hidden=true;
  }
  function actions(c) {
    const out=[];
    const button=(action,label,icon,danger=false)=>`<button type="button" class="icon-row-action${danger?' danger':''}" data-action="${action}" aria-label="${label}" title="${label}"><svg viewBox="0 0 24 24" aria-hidden="true">${icon}</svg></button>`;
    if (canSubmit && c.status==='DRAFT') out.push(button('submit','Submit for approval','<path d="M12 19V5"/><path d="m5 12 7-7 7 7"/>'));
    if (canApprove && c.status==='PENDING_APPROVAL') out.push(button('review','Review and decide','<path d="M8 4h8l3 3v13H5V4h3Z"/><path d="M9 12l2 2 4-4"/><path d="M9 8h4"/>'));
    if (canManage && c.status==='APPROVED' && c.channel==='WHATSAPP') out.push(button('prepare','Prepare outbound messages','<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>'));
    if (canManage && ['APPROVED','SCHEDULED'].includes(c.status)) out.push(button('stop','Stop campaign','<rect x="6" y="6" width="12" height="12" rx="2"/>',true));
    return out.join(' ');
  }
  function renderCampaigns() {
    $('campaignRows').innerHTML = campaigns.length ? campaigns.map(c => `<tr data-id="${esc(c.id)}"><td><span class="table-strong">${esc(c.name)} </span><small>${esc(c.objective||'No objective specified')}</small></td><td>${c.channel==='AI_CALL'?'AI calling':'WhatsApp'}</td><td>${esc(c.audience_name||'—')}</td><td>${c.recipient_count?`${c.eligible_count||0} eligible (${c.recipient_count} total)`:'Not selected'}</td><td>${c.budget_limit==null?'No cap':currency(c.budget_limit)}<small>Spent ${currency(c.actual_cost)}</small></td><td>${date(c.scheduled_at)}</td><td><span class="campaign-status ${esc(c.status.toLowerCase())}">${esc(c.status==='REJECTED'?'DISAPPROVED':c.status.replaceAll('_',' '))}</span>${c.rejection_reason?`<small>${esc(c.rejection_reason)}</small>`:''}</td><td class="actions-cell">${actions(c)}</td></tr>`).join('') : '<tr><td colspan="8" class="empty-row">No campaigns yet. Create a draft to get started.</td></tr>';
  }
  function renderAudiences(items) {
    $('audienceRows').innerHTML = items.length ? items.map(a=>`<tr><td><span class="table-strong">${esc(a.name)} </span><small>${esc(a.description||'')}</small></td><td>${a.source==='LEADS'?'Saved lead filters':(a.description?.includes('Leads Excel template')?'Excel import':'Imported contacts')}</td><td>${a.contacts}</td><td>${a.whatsapp_eligible}</td><td>${a.calling_eligible}</td><td>${date(a.created_at)}</td><td class="actions-cell">${a.source!=='LEADS'||canViewLeads?`<button type="button" class="icon-row-action" data-view-audience="${esc(a.id)}" data-audience-name="${esc(a.name)}" aria-label="View contacts for ${esc(a.name)}" title="View contacts"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg></button>`:''}${canDeleteAudiences?`<button type="button" class="icon-row-action danger" data-delete-audience="${esc(a.id)}" data-audience-name="${esc(a.name)}" aria-label="Delete audience ${esc(a.name)}" title="Delete audience"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="m19 6-1 14H6L5 6"/><path d="M10 11v5M14 11v5"/></svg></button>`:''}</td></tr>`).join('') : '<tr><td colspan="7" class="empty-row">No audiences imported yet.</td></tr>';
  }
  function eligibilityBadge(value) {
    const status=value||'SKIPPED';
    return `<span class="campaign-status ${status==='ELIGIBLE'?'approved':status==='OPTED_OUT'?'cancelled':'pending_approval'}">${esc(status)}</span>`;
  }
  async function openAudienceContacts(id, name) {
    $('audienceContactsTitle').textContent=name||'Audience contacts';
    $('audienceContactsSummary').textContent='Loading contacts…';
    $('audienceContactRows').innerHTML='<tr><td colspan="6" class="empty-row">Loading contacts…</td></tr>';
    show('audienceContactsModal');
    try {
      const data=await api(`${endpoint}/audiences/${encodeURIComponent(id)}/contacts`);
      const items=data.items||[];
      $('audienceContactsSummary').textContent=`${items.length} contact${items.length===1?'':'s'} · Eligibility is based on current channel permission records.`;
      $('audienceContactRows').innerHTML=items.length?items.map(contact=>`<tr><td><span class="table-strong">${esc(contact.full_name||'—')}</span>${contact.stage_name||contact.stage_code?`<small>${esc(contact.stage_name||contact.stage_code)}</small>`:''}</td><td>${esc(contact.phone||'—')}</td><td>${esc(contact.email||'—')}</td><td>${esc([contact.preferred_area,contact.property_type].filter(Boolean).join(' · ')||'—')}</td><td>${eligibilityBadge(contact.whatsapp_eligibility)}</td><td>${eligibilityBadge(contact.calling_eligibility)}</td></tr>`).join(''):'<tr><td colspan="6" class="empty-row">This audience has no contacts.</td></tr>';
    } catch(error) {
      $('audienceContactsSummary').textContent='Contacts could not be loaded.';
      $('audienceContactRows').innerHTML=`<tr><td colspan="6" class="empty-row">${esc(error.message)}</td></tr>`;
    }
  }
  function renderOutbound(items) {
    $('outboundRows').innerHTML=items.length?items.map(m=>`<tr><td><span class="table-strong">${esc(m.campaign_name)}</span></td><td>${esc(m.full_name)}</td><td>${esc(m.channel)}</td><td>${esc(m.to_address)}</td><td>${esc((m.body||'').slice(0,100))}${(m.body||'').length>100?'…':''}</td><td><span class="campaign-status ${m.status==='DELIVERED'?'approved':m.status==='FAILED'?'failed':'pending_approval'}">${esc(m.status)}</span></td><td>${date(m.updated_at||m.created_at)}</td></tr>`).join(''):'<tr><td colspan="7" class="empty-row">No outbound messages prepared yet.</td></tr>';
  }
  let activeReviewCampaignId=null;
  async function transition(id, action, details={}) {
    if (action==='stop' && !confirm('Stop this campaign? This records a stop request and cannot be undone.')) return;
    try {
      await api(`${endpoint}/${encodeURIComponent(id)}/${action}`, {method:'POST',body:JSON.stringify(details)});
      if(action==='approve'||action==='reject') hide('campaignReviewModal');
      message('campaignMessage',action==='approve'?'Campaign approved. Approval does not send messages or place calls.':action==='reject'?'Campaign disapproved. The reason is saved for the campaign creator.':action==='submit'?'Campaign submitted for manager review.':`Campaign ${action} recorded.`, 'success');
      await load();
    } catch(error) {
      if(action==='approve'||action==='reject') $('campaignReviewMessage').textContent=error.message;
      else message('campaignMessage',error.message);
    }
  }
  async function openCampaignReview(id) {
    try {
      const campaign=await api(`${endpoint}/${encodeURIComponent(id)}`);
      activeReviewCampaignId=String(campaign.id);
      $('campaignReviewTitle').textContent=`Review: ${campaign.name}`;
      $('reviewCreatedBy').textContent=campaign.created_by_name||'Workspace user';
      $('reviewChannel').textContent=campaign.channel==='AI_CALL'?'AI outbound call':'WhatsApp';
      const hasAudience=Boolean(campaign.audience_id);
      $('reviewAudienceField').hidden=!hasAudience;
      $('reviewRecipientsField').hidden=!hasAudience;
      $('reviewAudience').textContent=campaign.audience_name||'';
      $('reviewRecipients').textContent=`${campaign.eligible_count||0} eligible / ${campaign.skipped_count||0} skipped / ${campaign.opted_out_count||0} opted out / ${campaign.recipient_count||0} total`;
      $('reviewSchedule').textContent=campaign.scheduled_at?`${date(campaign.scheduled_at)} (${campaign.timezone||'UTC'})`:'Not scheduled';
      $('reviewObjective').textContent=campaign.objective||'No objective provided.';
      $('reviewContent').textContent=campaign.content||'';
      $('campaignReviewReason').value='';
      $('campaignReviewMessage').textContent='The selected audience contacts are included in the review. Approval does not send a message or place a call.';
      show('campaignReviewModal');
    } catch(error) { message('campaignMessage',error.message); }
  }
  $('campaignRows').addEventListener('click', async (event) => {
    const button=event.target.closest('button[data-action]'); if(!button) return;
    const tr=button.closest('tr'), id=tr.dataset.id, action=button.dataset.action;
    if(action==='review') { await openCampaignReview(id); return; }
    if(action==='prepare') {
      try { const result=await api(`${endpoint}/${encodeURIComponent(id)}/outbound/prepare`,{method:'POST',body:'{}'});message('campaignMessage',`Prepared ${result.queue.ready} outbound message(s). They are READY and have not been sent.`, 'success');await load(); }
      catch(error){message('campaignMessage',error.message);}
      return;
    }
    return transition(id,action);
  });
  if($('managerReviewOpen')) $('managerReviewOpen').addEventListener('click',()=>{
    $('campaignStatus').value='PENDING_APPROVAL';load();$('campaignList').scrollIntoView({behavior:'smooth',block:'start'});
  });
  if($('campaignReviewApprove')) $('campaignReviewApprove').addEventListener('click',()=>{
    if(activeReviewCampaignId)transition(activeReviewCampaignId,'approve');
  });
  if($('campaignReviewDisapprove')) $('campaignReviewDisapprove').addEventListener('click',()=>{
    const reason=$('campaignReviewReason').value.trim();
    if(!reason){$('campaignReviewMessage').textContent='Add a disapproval reason so the creator knows what to change.';$('campaignReviewReason').focus();return;}
    if(activeReviewCampaignId)transition(activeReviewCampaignId,'reject',{reason});
  });
  $('campaignOpen').addEventListener('click',()=>{if(canSubmit)show('campaignModal');});
  if($('createAudienceOpen')) $('createAudienceOpen').addEventListener('click',()=>{if(canSubmit)show('audienceChooserModal');});
  let leadPreviewReady=false;
  let selectedLeadIds=new Set(), leadPreviewItems=[], leadPreviewBaseSummary='';
  function updateLeadSelectionSummary(){
    const selectAll=$('leadPreviewSelectAll');
    if(selectAll){selectAll.disabled=leadPreviewItems.length===0;selectAll.checked=leadPreviewItems.length>0&&selectedLeadIds.size===leadPreviewItems.length;selectAll.indeterminate=selectedLeadIds.size>0&&selectedLeadIds.size<leadPreviewItems.length;}
    $('saveLeadAudience').disabled=!leadPreviewReady||selectedLeadIds.size===0;
    $('leadAudienceSummary').textContent=`${leadPreviewBaseSummary} · ${selectedLeadIds.size} selected for audience`;
  }
  async function loadLeadOptions() {
    try {
      const data=await api(`${endpoint}/audiences/lead-options`);
      audiencePickers.stage.setOptions('<option value="">Choose stages</option>',data.stages,'code','name');
      audiencePickers.area.setOptions('<option value="">Choose areas</option>',data.areas,'value','value');
      audiencePickers.property_type.setOptions('<option value="">Choose property types</option>',data.property_types,'value','value');
      audiencePickers.assigned_to.setOptions('<option value="">Choose agents</option>',data.agents,'id','full_name');
    } catch(error) { message('leadAudienceFormMessage',error.message); }
  }
  if($('createAudienceFromLeads')) $('createAudienceFromLeads').addEventListener('click',async()=>{if(!canSubmit)return;hide('audienceChooserModal');show('leadAudienceModal');await loadLeadOptions();});
  $('createAudienceFromExcel').addEventListener('click',()=>{if(!canSubmit)return;hide('audienceChooserModal');show('audienceModal');});
  const invalidateLeadPreview=()=>{leadPreviewReady=false;$('saveLeadAudience').disabled=true;$('leadAudienceSummary').textContent='Filters changed. Preview again before saving.';};
  $('leadAudienceForm').addEventListener('input',event=>{if(event.target.matches('.lead-audience-row-select')||event.target.id==='leadPreviewSelectAll')return;invalidateLeadPreview();});
  $('leadAudienceForm').addEventListener('change',event=>{if(event.target.matches('.lead-audience-row-select')||event.target.id==='leadPreviewSelectAll')return;invalidateLeadPreview();});
  $('leadAudienceForm').addEventListener('multi-picker-change',invalidateLeadPreview);
  $('previewLeadAudience').addEventListener('click',async()=>{
    const form=new FormData($('leadAudienceForm'));
    const filters=leadFilters(form);
    $('leadAudienceSummary').textContent='Checking matching leads and consent records…';
    try {
      const data=await api(`${endpoint}/audiences/preview-leads`,{method:'POST',body:JSON.stringify({channel:form.get('channel'),filters})});
      leadPreviewItems=data.items||[];selectedLeadIds=new Set(leadPreviewItems.map(lead=>String(lead.id)));
      leadPreviewBaseSummary=`${data.count} active leads with valid phone numbers · ${data.eligible_count} eligible · ${data.skipped_count} need channel permission · ${data.opted_out_count} opted out${data.count>200?' · showing first 200':''}`;
      $('leadPreviewRows').innerHTML=leadPreviewItems.length ? leadPreviewItems.map(lead=>`<tr><td><input type="checkbox" class="lead-audience-row-select" data-lead-select="${esc(lead.id)}" aria-label="Include ${esc(lead.full_name)}" checked></td><td><span class="table-strong">${esc(lead.full_name)}</span><small>${esc(lead.assigned_to_name||'Unassigned')}</small></td><td>${esc(lead.stage_name||lead.stage_code||'—')}</td><td>${esc(lead.preferred_area||'—')} · ${esc(lead.property_type||'—')} · ${lead.bedrooms==null?'Bedrooms not set':`${lead.bedrooms} bed`}</td><td>${esc(lead.phone)}</td><td><span class="campaign-status ${lead.eligibility==='ELIGIBLE'?'approved':lead.eligibility==='OPTED_OUT'?'cancelled':'pending_approval'}">${esc(lead.eligibility)}</span><small>${lead.eligibility==='ELIGIBLE'?`${esc(date(lead.consent_at))} · ${esc(lead.consent_source||'')}`:esc(lead.eligibility_reason||'Permission evidence missing')}</small>${root.dataset.canManageLeads==='true'?`<button type="button" class="row-action" data-consent-lead="${esc(lead.id)}" data-consent-name="${esc(lead.full_name)}">Record permission</button>`:''}</td></tr>`).join('') : '<tr><td colspan="6" class="empty-row">No active leads with valid phone numbers match these filters.</td></tr>';
      leadPreviewReady=true;updateLeadSelectionSummary();
    } catch(error) { leadPreviewReady=false;$('saveLeadAudience').disabled=true;message('leadAudienceFormMessage',error.message); }
  });
  $('leadAudienceForm').addEventListener('submit',async event=>{
    event.preventDefault(); if(!leadPreviewReady){message('leadAudienceFormMessage','Preview the matches before saving the audience.');return;}
    const form=new FormData(event.currentTarget);
    const filters=leadFilters(form);
    try {
      if(!selectedLeadIds.size){message('leadAudienceFormMessage','Select at least one matching lead for the audience.');return;}
      const data=await api(`${endpoint}/audiences/from-leads`,{method:'POST',body:JSON.stringify({name:form.get('name'),channel:form.get('channel'),filters,selected_lead_ids:[...selectedLeadIds]})});
      hide('leadAudienceModal');event.currentTarget.reset();Object.values(audiencePickers).forEach(picker=>picker.clear());leadPreviewReady=false;$('saveLeadAudience').disabled=true;selectedLeadIds=new Set();leadPreviewItems=[];leadPreviewBaseSummary='';$('leadPreviewSelectAll').checked=false;$('leadPreviewRows').innerHTML='<tr><td colspan="6" class="empty-row">No preview yet.</td></tr>';$('leadAudienceSummary').textContent='Preview first to check lead matches and channel permission.';
      message('campaignMessage',`Saved audience “${data.audience.name}” with ${data.audience.preview_count} selected lead(s).`,'success');await load();
    } catch(error) { message('leadAudienceFormMessage',error.message); }
  });
  $('leadPreviewRows').addEventListener('change',event=>{
    const checkbox=event.target.closest('[data-lead-select]');if(!checkbox)return;
    if(checkbox.checked)selectedLeadIds.add(checkbox.dataset.leadSelect);else selectedLeadIds.delete(checkbox.dataset.leadSelect);
    updateLeadSelectionSummary();
  });
  $('leadPreviewSelectAll').addEventListener('change',event=>{
    selectedLeadIds=event.target.checked?new Set(leadPreviewItems.map(lead=>String(lead.id))):new Set();
    $('leadPreviewRows').querySelectorAll('[data-lead-select]').forEach(checkbox=>{checkbox.checked=event.target.checked;});
    updateLeadSelectionSummary();
  });
  $('leadPreviewRows').addEventListener('click',event=>{
    const button=event.target.closest('[data-consent-lead]'); if(!button)return;
    const leadForm=$('leadAudienceForm'), channel=leadForm.elements.channel.value==='AI_CALL'?'MARKETING_CALL':'WHATSAPP';
    const form=$('leadConsentForm');form.elements.lead_id.value=button.dataset.consentLead;form.elements.channel.value=channel;
    form.elements.consent_given.value='true';form.elements.consent_at.value='';form.elements.consent_source.value='';form.elements.revoked_reason.value='';
    $('leadConsentTitle').textContent=`Record permission · ${button.dataset.consentName}`;toggleConsentFields();show('leadConsentModal');
  });
  $('audienceRows').addEventListener('click',event=>{
    const button=event.target.closest('[data-view-audience]');if(!button)return;
    openAudienceContacts(button.dataset.viewAudience,button.dataset.audienceName);
  });
  $('audienceRows').addEventListener('click',async event=>{
    const button=event.target.closest('[data-delete-audience]');if(!button)return;
    const name=button.dataset.audienceName;
    if(!confirm(`Delete audience “${name}”? Its contacts will be removed. Existing campaigns keep their recipient records but will be unlinked from this audience.`))return;
    button.disabled=true;
    try {
      await api(`${endpoint}/audiences/${encodeURIComponent(button.dataset.deleteAudience)}`,{method:'DELETE'});
      message('campaignMessage',`Audience “${name}” deleted.`, 'success');
      await load();
    } catch(error) {
      button.disabled=false;
      message('campaignMessage',error.message);
    }
  });
  function toggleConsentFields(){
    const granted=$('leadConsentState').value==='true';
    document.querySelectorAll('.consent-evidence').forEach(el=>el.hidden=!granted);
    $('consentRevokeReason').hidden=granted;
    $('leadConsentForm').elements.consent_at.required=granted;
    $('leadConsentForm').elements.consent_source.required=granted;
  }
  $('leadConsentState').addEventListener('change',toggleConsentFields);toggleConsentFields();
  $('leadConsentForm').addEventListener('submit',async event=>{
    event.preventDefault();const form=new FormData(event.currentTarget),data=Object.fromEntries(form.entries()),leadId=data.lead_id;
    data.consent_given=data.consent_given==='true';
    if(data.consent_at)data.consent_at=new Date(data.consent_at).toISOString();
    try{
      await api(`/t/${encodeURIComponent(slug)}/api/leads/${encodeURIComponent(leadId)}/marketing-consent`,{method:'PUT',body:JSON.stringify(data)});
      hide('leadConsentModal');message('leadAudienceFormMessage','Permission evidence saved and audit logged. Refreshing the preview.','success');
      $('previewLeadAudience').click();
    }catch(error){message('leadConsentMessage',error.message);}
  });
  document.querySelectorAll('[data-close]').forEach(b=>b.addEventListener('click',()=>hide(b.dataset.close)));
  document.querySelectorAll('.modal-backdrop').forEach(m=>m.addEventListener('click',e=>{if(e.target===m)hide(m.id);}));
  $('campaignForm').addEventListener('submit',async e=>{
    e.preventDefault(); const form=new FormData(e.currentTarget), data=Object.fromEntries(form.entries());
    data.audience_ids=campaignAudiencePicker.values();
    if(!data.audience_ids.length){message('campaignFormMessage','Choose at least one audience to create the campaign.');return;}
    if(data.scheduled_at) data.scheduled_at=new Date(data.scheduled_at).toISOString();
    for(const key of ['budget_limit','daily_limit']) if(data[key]==='') data[key]=null;
    try { await api(endpoint,{method:'POST',body:JSON.stringify(data)}); hide('campaignModal'); e.currentTarget.reset(); campaignAudiencePicker.clear(); message('campaignMessage','Campaign saved as a draft. No messages or calls were sent.','success'); await load(); }
    catch(error) { message('campaignFormMessage',error.message); }
  });
  $('audienceForm').addEventListener('submit',async e=>{
    e.preventDefault(); const form=new FormData(e.currentTarget), name=String(form.get('name')||'').trim(), file=$('audienceFile').files[0];
    if(!file)return;
    if(!file.name.toLowerCase().endsWith('.xlsx')){message('audienceFormMessage','Upload the Leads Excel template (.xlsx).');return;}
    if(file.size>10*1024*1024){message('audienceFormMessage','Excel workbook must be 10 MB or smaller.');return;}
    form.set('name',name);form.set('file',file);
    try {
      const response=await fetch(`${endpoint}/audiences/from-excel`,{method:'POST',credentials:'same-origin',body:form});
      const data=await response.json().catch(()=>({}));if(!response.ok)throw new Error(data.detail||'Unable to import this Excel audience.');
      hide('audienceModal');e.currentTarget.reset();
      message('campaignMessage',`Imported Excel audience “${data.audience.name}”: ${data.imported_rows} contact(s) added, ${data.invalid_rows} invalid row(s) skipped. Contacts without documented channel consent remain ineligible.`,'success');await load();
    } catch(error) { message('audienceFormMessage',error.message); }
  });  $('campaignRefresh').addEventListener('click',load); $('campaignStatus').addEventListener('change',load); $('campaignChannel').addEventListener('change',load);
  $('outboundRefresh').addEventListener('click',load);
  let timer; $('campaignSearch').addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(load,250);});
  load();
})();
