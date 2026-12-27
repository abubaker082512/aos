(() => {
  const slug = document.body.dataset.tenantSlug;
  const api = (path, options = {}) => fetch(`/t/${encodeURIComponent(slug)}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[char]));
  const rows = document.querySelector('#viewRows');
  const form = document.querySelector('#viewForm');
  const modal = document.querySelector('#viewModal');
  const message = document.querySelector('#viewMessage');
  let data = { viewings: [], requests: [], users: [], canViewActivity: false };
  let options = { leads: [], properties: [], users: [] };

  function showMessage(text, type = 'error') {
    message.innerHTML = text ? `<div class="inline-message ${type}">${esc(text)}</div>` : '';
  }
  function openModal() {
    modal.hidden = false;
    document.body.classList.add('modal-open');
  }
  function closeModal() {
    modal.hidden = true;
    document.body.classList.remove('modal-open');
    document.querySelector('#viewFormMessage').innerHTML = '';
  }
  function dateLabel(value) {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '—' : esc(date.toLocaleString());
  }
  function statusClass(value) {
    return String(value || '').toLowerCase().replaceAll('_', '-');
  }
  function userOptions(selectedId = '') {
    return `<option value="">Unassigned</option>${options.users.map(user =>
      `<option value="${esc(user.id)}" ${String(user.id) === String(selectedId) ? 'selected' : ''}>${esc(user.full_name)}${user.role_name ? ` · ${esc(user.role_name)}` : ''}</option>`
    ).join('')}`;
  }
  function editIcon(attributes) {
    return `<button type="button" class="row-action icon-row-action" ${attributes} title="Edit viewing" aria-label="Edit viewing"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L9 17l-4 1 1-4Z"/></svg></button>`;
  }
  function rowActions(source, id) {
    const editAttribute = source === 'BRAIN' ? 'data-edit-request' : 'data-edit-viewing';
    return `<div class="viewing-row-actions">
      ${editIcon(`${editAttribute}="${esc(id)}"`)}
      ${data.canViewActivity ? `<div class="viewing-more-wrap">
        <button type="button" class="viewing-more-button" data-menu-toggle aria-label="More viewing actions" title="More actions" aria-haspopup="menu" aria-expanded="false">
          <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="5" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="12" cy="19" r="1.8"/></svg>
        </button>
        <div class="viewing-more-menu" role="menu" hidden>
          <button type="button" role="menuitem" data-view-activity="${source}" data-record-id="${esc(id)}">Activity log</button>
        </div>
      </div>` : ''}
    </div>`;
  }
  function closeRowMenus(except = null) {
    document.querySelectorAll('.viewing-more-menu').forEach(menu => {
      if (menu === except) return;
      menu.hidden = true;
      menu.closest('.viewing-more-wrap')?.querySelector('[data-menu-toggle]')?.setAttribute('aria-expanded', 'false');
    });
  }
  function activityTitle(action) {
    return ({
      VIEWING_CREATED: 'Viewing scheduled',
      VIEWING_UPDATED: 'Viewing details updated',
      BRAIN_VIEWING_REQUEST_ASSIGNED: 'Assignment updated',
    })[action] || 'Viewing activity';
  }
  function displayChange(value) {
    if (value === null || value === undefined || value === '') return '—';
    return String(value);
  }
  async function openActivity(source, recordId) {
    closeRowMenus();
    const activityModal = document.querySelector('#viewActivityModal');
    const activityList = document.querySelector('#viewActivityList');
    const recordTitle = document.querySelector('#viewActivityRecord');
    const item = source === 'BRAIN'
      ? data.requests.find(request => String(request.id) === String(recordId))
      : data.viewings.find(viewing => String(viewing.id) === String(recordId));
    recordTitle.textContent = item
      ? `${item.lead_name || 'Lead'} · ${item.reference_number || item.property_title || 'Viewing'}`
      : 'Viewing record';
    activityList.innerHTML = '<div class="viewing-activity-loading">Loading activity…</div>';
    activityModal.hidden = false;
    document.body.classList.add('modal-open');
    try {
      const response = await api(`/api/viewings/${encodeURIComponent(recordId)}/activity?source=${encodeURIComponent(source)}`);
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail || 'Unable to load activity logs.');
      if (!result.items?.length) {
        activityList.innerHTML = '<div class="viewing-activity-empty"><span>✓</span><strong>No activity yet</strong><small>Changes to this viewing will appear here.</small></div>';
        return;
      }
      activityList.innerHTML = result.items.map(entry => {
        const details = entry.details || {};
        const changes = Object.entries(details.changes || {});
        const initial = String(entry.actor_name || 'U').trim().charAt(0).toUpperCase() || 'U';
        return `<article class="viewing-activity-event">
          <div class="viewing-activity-avatar">${esc(initial)}</div>
          <div class="viewing-activity-body">
            <div class="viewing-activity-byline"><strong>${esc(entry.actor_name || 'Workspace user')}</strong><time>${dateLabel(entry.created_at)}</time></div>
            <h3>${esc(activityTitle(entry.action))}</h3>
            ${changes.length ? `<div class="viewing-activity-changes">${changes.map(([field, change]) => `<div><span>${esc(field)}</span><strong>${esc(displayChange(change?.from))}<b aria-hidden="true"> → </b>${esc(displayChange(change?.to))}</strong></div>`).join('')}</div>` : `<p class="viewing-activity-note">${entry.action === 'VIEWING_UPDATED' ? 'Viewing was updated.' : entry.action === 'BRAIN_VIEWING_REQUEST_ASSIGNED' ? 'Assignment was updated.' : 'Viewing was created.'}</p>`}
          </div>
        </article>`;
      }).join('');
    } catch (error) {
      activityList.innerHTML = `<div class="viewing-activity-error">${esc(error.message)}</div>`;
    }
  }
  function closeActivity() {
    document.querySelector('#viewActivityModal').hidden = true;
    document.body.classList.remove('modal-open');
  }

  async function loadOptions(leadId = '', includePropertyId = '', assignedUserId = '') {
    const params = new URLSearchParams();
    if (leadId) params.set('lead_id', leadId);
    if (includePropertyId) params.set('include_property_id', includePropertyId);
    const response = await api(`/api/viewing-options?${params}`);
    if (!response.ok) throw new Error('Unable to load viewing form options.');
    options = await response.json();
    const lead = document.querySelector('#viewLead');
    const property = document.querySelector('#viewProperty');
    lead.innerHTML = '<option value="">Select customer</option>' + options.leads.map(item =>
      `<option value="${esc(item.id)}">${esc(item.full_name)}</option>`
    ).join('');
    lead.value = leadId || '';
    property.disabled = !leadId;
    property.innerHTML = `<option value="">${leadId ? (options.properties.length ? 'Select property' : 'No properties associated with this lead') : 'Select a customer first'}</option>` + options.properties.map(item =>
      `<option value="${esc(item.id)}">${esc(item.reference_number)} · ${esc(item.title)}</option>`
    ).join('');
    property.value = includePropertyId || '';
    document.querySelector('#viewAssignedUser').innerHTML = userOptions(assignedUserId);
  }

  function render() {
    const selectedStatus = document.querySelector('#viewStatus').value;
    const selectedAssignment = document.querySelector('#viewAssignment').value;
    const upcomingOnly = document.querySelector('#viewUpcomingOnly').checked;
    let viewings = data.viewings;
    if (upcomingOnly) viewings = viewings.filter(item => new Date(item.scheduled_at) >= new Date());
    if (selectedStatus) viewings = viewings.filter(item => item.status === selectedStatus);
    if (selectedAssignment === 'ASSIGNED') viewings = viewings.filter(item => item.assigned_user_id || item.assigned_agent_name);
    if (selectedAssignment === 'UNASSIGNED') viewings = viewings.filter(item => !item.assigned_user_id && !item.assigned_agent_name);

    let requests = data.requests;
    if (upcomingOnly || selectedStatus) requests = [];
    if (selectedAssignment === 'ASSIGNED') requests = requests.filter(item => item.assignment_status === 'ASSIGNED');
    if (selectedAssignment === 'UNASSIGNED') requests = requests.filter(item => item.assignment_status !== 'ASSIGNED');

    const viewingRows = viewings.map(item => ({ ...item, rowType: 'manual' }));
    const requestRows = requests.map(item => ({ ...item, rowType: 'brain' }));
    const merged = [...requestRows, ...viewingRows].sort((left, right) => {
      const leftDate = new Date(left.rowType === 'brain' ? left.created_at : left.scheduled_at).getTime();
      const rightDate = new Date(right.rowType === 'brain' ? right.created_at : right.scheduled_at).getTime();
      return rightDate - leftDate;
    });
    if (!merged.length) {
      rows.innerHTML = '<tr><td colspan="7" class="empty-row">No viewings or requests match these filters.</td></tr>';
      return;
    }

    rows.innerHTML = merged.map(item => {
      if (item.rowType === 'brain') {
        const assigned = item.assignment_status === 'ASSIGNED';
        return `<tr data-request-row="${esc(item.id)}" class="viewing-request-row">
          <td><span class="table-strong">${dateLabel(item.created_at)}</span><small>Request received</small><small>Preferred: ${esc(item.preferred_time_text || 'Not specified')}</small></td>
          <td><span class="table-strong">${esc(item.lead_name || 'Website visitor')}</span></td>
          <td><span class="table-strong">${esc(item.reference_number || 'No property selected')}</span><small>${esc(item.property_title || 'General viewing enquiry')}</small></td>
          <td><span class="viewing-source brain">Website Brain</span></td>
          <td><span class="viewing-assignee-name ${assigned ? 'is-assigned' : ''}">${esc(item.assigned_agent_name || 'Unassigned')}</span></td>
          <td><span class="viewing-status ${assigned ? 'assigned' : 'pending'}">${assigned ? 'Assigned' : 'Pending'}</span></td>
          <td class="actions-cell"><button type="button" class="row-action" data-confirm-request="${esc(item.id)}" title="Schedule confirmed viewing from this request">Schedule</button>${rowActions('BRAIN', item.id)}</td>
        </tr>`;
      }
      return `<tr>
        <td><span class="table-strong">${dateLabel(item.scheduled_at)}</span><small>Scheduled visit</small></td>
        <td><span class="table-strong">${esc(item.lead_name)}</span></td>
        <td><span class="table-strong">${esc(item.reference_number)}</span><small>${esc(item.property_title)}</small></td>
        <td><span class="viewing-source manual">Manual</span></td>
        <td><span class="viewing-assignee-name ${item.assigned_agent_name ? 'is-assigned' : ''}">${esc(item.assigned_agent_name || 'Unassigned')}</span></td>
        <td><span class="viewing-status ${statusClass(item.status)}">${esc(String(item.status || '').replaceAll('_', ' '))}</span></td>
        <td class="actions-cell">${rowActions('MANUAL', item.id)}</td>
      </tr>`;
    }).join('');
  }

  async function load() {
    showMessage('');
    rows.innerHTML = '<tr><td colspan="7" class="empty-row">Loading viewings…</td></tr>';
    try {
      const [viewingsResponse, requestsResponse] = await Promise.all([
        api('/api/viewings'),
        api('/api/brain-viewing-requests'),
      ]);
      if (!viewingsResponse.ok || !requestsResponse.ok) throw new Error('Unable to load viewings.');
      const [viewingsData, requestsData] = await Promise.all([viewingsResponse.json(), requestsResponse.json()]);
      data = {
        viewings: viewingsData.items || [],
        requests: requestsData.items || [],
        users: requestsData.users || [],
        canViewActivity: viewingsData.can_view_activity === true,
      };
      // Brain requests and the schedule form share the same workspace user list.
      options.users = data.users;
      document.querySelector('#viewUpcoming').textContent = viewingsData.stats.upcoming ?? 0;
      document.querySelector('#viewConfirmed').textContent = viewingsData.stats.confirmed ?? 0;
      document.querySelector('#viewCompleted').textContent = viewingsData.stats.completed ?? 0;
      document.querySelector('#viewCancelled').textContent = viewingsData.stats.cancelled ?? 0;
      render();
    } catch (error) {
      rows.innerHTML = '<tr><td colspan="7" class="empty-row error">Unable to load viewings.</td></tr>';
      showMessage(error.message);
    }
  }

  function reset() {
    form.reset();
    document.querySelector('#viewId').value = '';
    document.querySelector('#viewRequestId').value = '';
    document.querySelector('#viewModalTitle').textContent = 'Schedule viewing';
    document.querySelector('#viewRequestContext').hidden = true;
    ['#viewLead', '#viewProperty', '#viewScheduledAt', '#viewFormStatus'].forEach(selector => {
      const field = document.querySelector(selector);
      field.closest('label').hidden = false;
      field.required = ['#viewLead', '#viewProperty', '#viewScheduledAt'].includes(selector);
    });
    document.querySelector('#viewNotes').closest('.full-field').hidden = false;
    document.querySelector('#viewFormSubmit').textContent = 'Save viewing';
    document.querySelector('#viewFormStatus').value = 'PROPOSED';
    document.querySelector('#viewAssignedUser').innerHTML = '<option value="">Unassigned</option>';
    document.querySelector('#viewProperty').disabled = true;
    document.querySelector('#viewProperty').innerHTML = '<option value="">Select a customer first</option>';
  }

  async function edit(id) {
    const item = data.viewings.find(viewing => String(viewing.id) === String(id));
    if (!item) return;
    reset();
    document.querySelector('#viewId').value = item.id;
    await loadOptions(item.lead_id, item.property_id, item.assigned_user_id || '');
    const localDate = new Date(new Date(item.scheduled_at).getTime() - new Date().getTimezoneOffset() * 60000);
    document.querySelector('#viewScheduledAt').value = localDate.toISOString().slice(0, 16);
    document.querySelector('#viewFormStatus').value = item.status;
    document.querySelector('#viewNotes').value = item.notes || '';
    document.querySelector('#viewModalTitle').textContent = 'Edit viewing';
    openModal();
  }

  function editRequest(id) {
    const item = data.requests.find(request => String(request.id) === String(id));
    if (!item) return;
    reset();
    document.querySelector('#viewRequestId').value = item.id;
    document.querySelector('#viewModalTitle').textContent = 'Edit viewing request';
    document.querySelector('#viewRequestContext').innerHTML = `
      
      <strong>${esc(item.lead_name || 'Website visitor')}</strong>
      <span>${esc(item.reference_number || 'No property selected')} · ${esc(item.property_title || 'General viewing enquiry')}</span>
      <small>Preferred time: ${esc(item.preferred_time_text || 'Not specified')}</small>`;
    document.querySelector('#viewRequestContext').hidden = false;
    ['#viewLead', '#viewProperty', '#viewScheduledAt', '#viewFormStatus'].forEach(selector => {
      const field = document.querySelector(selector);
      field.closest('label').hidden = true;
      field.required = false;
    });
    document.querySelector('#viewNotes').closest('.full-field').hidden = true;
    document.querySelector('#viewAssignedUser').innerHTML = userOptions(item.assigned_to || '');
    document.querySelector('#viewFormSubmit').textContent = 'Save assignment';
    openModal();
  }

  document.querySelector('#addViewingButton').addEventListener('click', async () => {
    reset();
    try {
      await loadOptions();
      openModal();
    } catch (error) {
      showMessage(error.message);
    }
  });
  document.querySelector('#viewLead').addEventListener('change', async event => {
    try {
      await loadOptions(event.target.value);
    } catch (error) {
      document.querySelector('#viewFormMessage').innerHTML = `<div class="inline-message error">${esc(error.message)}</div>`;
    }
  });
  document.querySelector('#closeViewModal').addEventListener('click', closeModal);
  document.querySelector('#cancelView').addEventListener('click', closeModal);
  document.querySelector('#viewRefresh').addEventListener('click', load);
  document.querySelector('#viewStatus').addEventListener('change', render);
  document.querySelector('#viewAssignment').addEventListener('change', render);
  document.querySelector('#viewUpcomingOnly').addEventListener('change', render);

  rows.addEventListener('click', async event => {
    const menuToggle = event.target.closest('[data-menu-toggle]');
    if (menuToggle) {
      const menu = menuToggle.parentElement.querySelector('.viewing-more-menu');
      const shouldOpen = menu.hidden;
      closeRowMenus(menu);
      menu.hidden = !shouldOpen;
      menuToggle.setAttribute('aria-expanded', String(shouldOpen));
      if (shouldOpen) {
        const buttonRect = menuToggle.getBoundingClientRect();
        const menuRect = menu.getBoundingClientRect();
        const top = Math.min(buttonRect.bottom + 6, window.innerHeight - menuRect.height - 10);
        const left = Math.min(Math.max(10, buttonRect.right - menuRect.width), window.innerWidth - menuRect.width - 10);
        menu.style.top = `${Math.max(10, top)}px`;
        menu.style.left = `${left}px`;
      }
      return;
    }
    const activityButton = event.target.closest('[data-view-activity]');
    if (activityButton) {
      await openActivity(activityButton.dataset.viewActivity, activityButton.dataset.recordId);
      return;
    }
    const confirmBtn = event.target.closest('[data-confirm-request]');
    if (confirmBtn) {
      const req = data.requests.find(r => String(r.id) === String(confirmBtn.dataset.confirmRequest));
      if (req) {
        reset();
        try {
          await loadOptions(req.lead_id || '', req.property_id || '', req.assigned_to || '');
          document.querySelector('#viewFormStatus').value = 'CONFIRMED';
          document.querySelector('#viewNotes').value = req.preferred_time_text ? `From Website Brain request (preferred: ${req.preferred_time_text})` : 'Confirmed from Website Brain request';
          document.querySelector('#viewModalTitle').textContent = 'Confirm & schedule viewing';
          openModal();
        } catch (error) {
          showMessage(error.message);
        }
      }
      return;
    }
    const requestEditButton = event.target.closest('[data-edit-request]');
    if (requestEditButton) {
      editRequest(requestEditButton.dataset.editRequest);
      return;
    }
    const editButton = event.target.closest('[data-edit-viewing]');
    if (editButton) {
      try { await edit(editButton.dataset.editViewing); }
      catch (error) { showMessage(error.message); }
      return;
    }
  });
  document.addEventListener('click', event => {
    if (!event.target.closest('.viewing-more-wrap')) closeRowMenus();
  });
  window.addEventListener('scroll', () => closeRowMenus(), true);
  document.querySelector('#closeViewActivity').addEventListener('click', closeActivity);
  document.querySelector('#viewActivityModal').addEventListener('click', event => {
    if (event.target.id === 'viewActivityModal') closeActivity();
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      closeRowMenus();
      if (!document.querySelector('#viewActivityModal').hidden) closeActivity();
    }
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const id = document.querySelector('#viewId').value;
    const requestId = document.querySelector('#viewRequestId').value;
    if (requestId) {
      const response = await api(`/api/brain-viewing-requests/${encodeURIComponent(requestId)}/assign`, {
        method: 'POST', body: JSON.stringify({ assigned_to: document.querySelector('#viewAssignedUser').value || null }),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) {
        document.querySelector('#viewFormMessage').innerHTML = `<div class="inline-message error">${esc(result.detail || 'Unable to save assignment.')}</div>`;
        return;
      }
      closeModal();
      showMessage('Viewing request assignment saved.', 'success');
      await load();
      return;
    }
    const body = {
      lead_id: document.querySelector('#viewLead').value,
      property_id: document.querySelector('#viewProperty').value,
      scheduled_at: document.querySelector('#viewScheduledAt').value,
      status: document.querySelector('#viewFormStatus').value,
      assigned_user_id: document.querySelector('#viewAssignedUser').value || null,
      notes: document.querySelector('#viewNotes').value,
    };
    const response = await api(id ? `/api/viewings/${encodeURIComponent(id)}` : '/api/viewings', {
      method: id ? 'PUT' : 'POST', body: JSON.stringify(body),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      document.querySelector('#viewFormMessage').innerHTML = `<div class="inline-message error">${esc(result.detail || 'Unable to save viewing.')}</div>`;
      return;
    }
    closeModal();
    showMessage(id ? 'Viewing updated.' : 'Viewing scheduled.', 'success');
    await load();
  });

  document.querySelector('#viewModal').addEventListener('click', event => {
    if (event.target === modal) closeModal();
  });
  const logoutButton = document.querySelector('#logoutButton');
  if (logoutButton) logoutButton.addEventListener('click', async () => {
    const response = await api('/api/auth/logout', { method: 'POST' });
    const result = await response.json();
    location.href = result.redirect;
  });
  load();
})();
