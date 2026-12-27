const brainRequestApi = (path, options = {}) => fetch(`/t/${document.body.dataset.tenantSlug}${path}`, {
  headers: { 'Content-Type': 'application/json' },
  ...options,
});
const brainRequestEsc = value => String(value ?? '').replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[char]));

async function loadBrainRequests() {
  const body = document.querySelector('#brainRequestRows');
  if (!body) return;
  const message = document.querySelector('#brainRequestMessage');
  try {
    const response = await brainRequestApi('/api/brain-viewing-requests');
    if (!response.ok) throw new Error('Unable to load viewing requests.');
    const data = await response.json();
    const items = data.items || [];
    const agents = data.agents || [];
    const pending = items.filter(item => item.assignment_status !== 'ASSIGNED').length;
    document.querySelector('#brainPendingCount').textContent = pending;
    document.querySelector('#brainAssignedCount').textContent = items.length - pending;
    body.innerHTML = items.length ? items.map(item => {
      const assigned = item.assignment_status === 'ASSIGNED';
      const options = ['<option value="">Assign to an agent</option>', ...agents.map(agent =>
        `<option value="${brainRequestEsc(agent.id)}" ${String(agent.id) === String(item.assigned_to) ? 'selected' : ''}>${brainRequestEsc(agent.full_name)}</option>`
      )].join('');
      return `<tr data-request-row="${brainRequestEsc(item.id)}">
        <td><span class="table-strong">${brainRequestEsc(item.lead_name || 'Website Visitor')}</span></td>
        <td><span class="table-strong">${brainRequestEsc(item.reference_number || 'No property selected')}</span><small>${brainRequestEsc(item.property_title || 'General viewing enquiry')}</small></td>
        <td><span class="brain-request-type">${brainRequestEsc((item.request_type || 'VIEWING').replaceAll('_', ' '))}</span><small>${brainRequestEsc(item.preferred_time_text || 'No preferred time provided')}</small></td>
        <td class="brain-request-date">${brainRequestEsc(item.created_at ? new Date(item.created_at).toLocaleString() : '—')}</td>
        <td><select class="brain-agent-select" aria-label="Assigned to agent for ${brainRequestEsc(item.lead_name || 'this request')}">${options}</select></td>
        <td><span class="brain-assignment-status ${assigned ? 'assigned' : 'pending'}">${assigned ? 'Assigned' : 'Pending'}</span></td>
        <td><button type="button" class="btn btn-primary compact brain-assign-button" data-assign-request="${brainRequestEsc(item.id)}">${assigned ? 'Save assignment' : 'Assign request'}</button></td>
      </tr>`;
    }).join('') : '<tr><td colspan="7" class="empty-row">No viewing requests yet. New requests from Website Brain will appear here.</td></tr>';
    message.innerHTML = '';
  } catch (error) {
    body.innerHTML = '<tr><td colspan="7" class="empty-row error">Unable to load viewing requests.</td></tr>';
    message.innerHTML = `<div class="inline-message error">${brainRequestEsc(error.message)}</div>`;
    console.error('Viewing requests load failed:', error);
  }
}

document.querySelector('#brainRequestRows')?.addEventListener('click', async event => {
  const button = event.target.closest('[data-assign-request]');
  if (!button) return;
  const row = button.closest('[data-request-row]');
  const select = row?.querySelector('.brain-agent-select');
  if (!select) return;
  button.disabled = true;
  button.textContent = 'Saving…';
  try {
    const response = await brainRequestApi(`/api/brain-viewing-requests/${encodeURIComponent(button.dataset.assignRequest)}/assign`, {
      method: 'POST',
      body: JSON.stringify({ assigned_to: select.value || null }),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || 'Could not update the assignment.');
    document.querySelector('#brainRequestMessage').innerHTML = '<div class="inline-message success">Viewing request assignment saved.</div>';
    await loadBrainRequests();
  } catch (error) {
    document.querySelector('#brainRequestMessage').innerHTML = `<div class="inline-message error">${brainRequestEsc(error.message)}</div>`;
    button.disabled = false;
    button.textContent = 'Retry';
  }
});

const previousViewingRefresh = document.querySelector('#viewRefresh')?.onclick;
if (document.querySelector('#viewRefresh')) {
  document.querySelector('#viewRefresh').onclick = () => {
    previousViewingRefresh?.();
    loadBrainRequests();
  };
}
loadBrainRequests();
