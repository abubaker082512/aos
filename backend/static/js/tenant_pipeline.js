const slug = document.body.dataset.tenantSlug;

const api = (path, options = {}) => fetch(`/t/${slug}${path}`, {
    headers: {
        'Content-Type': 'application/json',
        ...(options.headers || {})
    },
    ...options
});

const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#039;'
}[char]));

const board = document.querySelector('#pipelineBoard');
const statsBox = document.querySelector('#pipelineStageStats');
const modal = document.querySelector('#pipelineStageModal');
const modalContent = document.querySelector('#pipelineModalContent');
const modalTitle = document.querySelector('#pipelineModalTitle');
const modalSubtitle = document.querySelector('#pipelineModalSubtitle');
const modalClose = document.querySelector('#pipelineModalClose');
let openStageCode = null;
const messageBox = document.querySelector('#pipelineMessage');
const refreshButton = document.querySelector('#refreshPipelineBtn');

const searchInput = document.querySelector('#pipelineSearch');
const stageFilter = document.querySelector('#pipelineStageFilter');
const purposeFilter = document.querySelector('#pipelinePurposeFilter');
const clearFiltersButton = document.querySelector('#clearPipelineFilters');
const stagePageCode = String(document.body.dataset.pipelineStageCode || '').toUpperCase();
const stagePageTitle = document.querySelector('#pipelineStagePageTitle');
const stagePageSummary = document.querySelector('#pipelineStagePageSummary');
const stagePageLeads = document.querySelector('#pipelineStageLeads');
const stagePageSearch = document.querySelector('#pipelineStageSearch');
const stagePagePurpose = document.querySelector('#pipelineStagePurposeFilter');
const stagePageRefresh = document.querySelector('#refreshStagePipelineBtn');

let currentStages = [];
let searchTimer = null;
let stagePageNumber = 1;
const stagePageSize = 9;

const descriptions = {
    NEW: 'A fresh lead has entered the CRM and is waiting for first contact from the sales team.',
    CONTACTED: 'Initial communication has started and the team is collecting early requirements.',
    QUALIFIED: 'The customer requirement is clear and this is a genuine buying or renting opportunity.',
    PROPERTY_SHARED: 'Brain returned one or more matching properties to the customer.',
    VIEWING: 'A viewing request is in progress or a property visit has been scheduled.',
    WON: 'The opportunity has been successfully converted into a closed deal.',
    LOST: 'The opportunity did not convert and is now closed unless it is reopened later.'
};

const summaryCodes = ['NEW', 'CONTACTED', 'QUALIFIED', 'PROPERTY_SHARED', 'VIEWING', 'WON', 'LOST'];

function titleCase(value) {
    return String(value || '')
        .toLowerCase()
        .replace(/_/g, ' ')
        .replace(/\b\w/g, (m) => m.toUpperCase());
}

function initials(name) {
    return String(name || 'Lead')
        .trim()
        .split(/\s+/)
        .filter(Boolean)
        .slice(0, 2)
        .map((part) => part[0].toUpperCase())
        .join('') || 'L';
}

function cssStage(code) {
    return `stage-${String(code || 'NEW').toLowerCase().replaceAll('_', '-')}`;
}

function money(value, currency = 'AED') {
    if (value === null || value === undefined || value === '') return '—';

    const number = Number(value);
    if (Number.isNaN(number)) {
        return `${esc(currency || 'AED')} ${esc(value)}`;
    }

    return `${esc(currency || 'AED')} ${number.toLocaleString()}`;
}

function requirementMain(lead) {
    const purpose = String(lead.purpose || '').toUpperCase();

    if (purpose === 'SALE' || purpose === 'BUY') return 'Buy';
    if (purpose === 'RENT') return 'Rent';

    return lead.purpose ? titleCase(lead.purpose) : 'General';
}

function requirementSub(lead) {
    const bits = [
        lead.property_type,
        lead.bedrooms ? `${lead.bedrooms} BR` : null,
        lead.preferred_area
    ].filter(Boolean);

    return bits.length ? bits.join(' · ') : 'Requirements not complete';
}

function nextStageFor(code) {
    const index = currentStages.findIndex((stage) => stage.code === code);
    return index >= 0 && index < currentStages.length - 1 ? currentStages[index + 1] : null;
}

function previousStageFor(code) {
    const index = currentStages.findIndex((stage) => stage.code === code);
    return index > 0 ? currentStages[index - 1] : null;
}

function getFilters() {
    return {
        search: String(searchInput?.value || '').trim().toLowerCase(),
        purpose: String(purposeFilter?.value || 'ALL').toUpperCase()
    };
}

function leadMatchesSearch(lead, search) {
    if (!search) return true;

    const owner = lead.assigned_to_name || lead.owner_name || lead.assigned_to || '';
    const searchable = [
        lead.full_name,
        lead.phone,
        lead.email,
        lead.lead_source,
        lead.preferred_area,
        lead.property_type,
        lead.bedrooms,
        lead.currency,
        lead.budget_min,
        lead.budget_max,
        lead.notes,
        owner
    ]
        .filter((value) => value !== null && value !== undefined)
        .join(' ')
        .toLowerCase();

    return searchable.includes(search);
}

function leadMatchesPurpose(lead, selectedPurpose) {
    if (selectedPurpose === 'ALL') return true;

    let purpose = String(lead.purpose || '').toUpperCase();
    if (purpose === 'BUY') purpose = 'SALE';

    return purpose === selectedPurpose;
}

function filteredStages() {
    const filters = getFilters();

    return currentStages
        .map((stage) => ({
            ...stage,
            leads: (Array.isArray(stage.leads) ? stage.leads : []).filter((lead) => (
                leadMatchesSearch(lead, filters.search) && leadMatchesPurpose(lead, filters.purpose)
            ))
        }));
}

function totalVisibleLeads(stages) {
    return stages.reduce((total, stage) => total + (Array.isArray(stage.leads) ? stage.leads.length : 0), 0);
}

function renderSummary(stagesForCounts = currentStages) {
    const counts = Object.fromEntries(
        stagesForCounts.map((stage) => [String(stage.code || '').toUpperCase(), (stage.leads || []).length])
    );

    statsBox.innerHTML = summaryCodes
        .filter((code) => counts[code] !== undefined || descriptions[code])
        .map((code) => `
            <div class="pipeline-overview-stat ${cssStage(code)}">
                <span class="pipeline-overview-stat-label">${esc(titleCase(code))}</span>
                <span class="pipeline-overview-stat-value">${counts[code] || 0}</span>
            </div>
        `)
        .join('');
}

function renderStageGuide() {
    if (!stageGuideBox) return;

    stageGuideBox.innerHTML = currentStages.map((stage, index) => {
        const code = String(stage.code || '').toUpperCase();
        const next = nextStageFor(code);
        let nextText = 'This is the final stage.';

        if (code === 'WON') {
            nextText = 'Outcome: deal successfully closed.';
        } else if (code === 'LOST') {
            nextText = 'Outcome: opportunity closed without conversion.';
        } else if (next) {
            nextText = `Next step: move to ${next.name || titleCase(next.code)} when the stage objective is completed.`;
        }

        return `
            <article class="pipeline-guide-card ${cssStage(code)}">
                <div class="pipeline-guide-card-top">
                    <span class="pipeline-guide-order">${String(index + 1).padStart(2, '0')}</span>
                    <h3>${esc(stage.name || titleCase(code))}</h3>
                </div>
                <p>${esc(descriptions[code] || 'Manage opportunities in this stage.')}</p>
                <div class="pipeline-guide-next">${esc(nextText)}</div>
            </article>
        `;
    }).join('');
}

function populateStageFilter() {
    if (!stageFilter) return;

    const selected = stageFilter.value || 'ALL';

    stageFilter.innerHTML = `
        <option value="ALL">All stages</option>
        ${currentStages.map((stage) => `
            <option value="${esc(stage.code)}">${esc(stage.name || titleCase(stage.code))}</option>
        `).join('')}
    `;

    const stillExists = Array.from(stageFilter.options).some((option) => option.value === selected);
    stageFilter.value = stillExists ? selected : 'ALL';
}

function renderNextButton(lead, stage) {
    if (stage.code === 'WON') {
        return '<button type="button" class="pipeline-next won" disabled>✓ Won</button>';
    }

    if (stage.code === 'LOST') {
        return `
            <button type="button" class="pipeline-next closed" data-action="reopen" data-lead-id="${lead.id}">
                ↺ Reopen
            </button>
        `;
    }

    if (stage.code === 'VIEWING') {
        return `<div class="pipeline-stage-outcome-actions">
            <button type="button" class="pipeline-outcome-won" data-action="move-won" data-lead-id="${lead.id}">Won</button>
            <button type="button" class="pipeline-mark-lost" data-action="move-lost" data-lead-id="${lead.id}">Lost</button>
        </div>`;
    }

    const next = nextStageFor(stage.code);
    if (!next) {
        return '<button type="button" class="pipeline-next closed" disabled>Closed</button>';
    }

    const nextButton = `
        <button
            type="button"
            class="pipeline-next"
            data-action="move-next"
            data-lead-id="${lead.id}"
            data-stage-code="${esc(stage.code)}"
        >
            Move to ${esc(next.name || titleCase(next.code))}
        </button>
    `;

    if (stage.code === 'PROPERTY_SHARED') {
        return `<div class="pipeline-stage-outcome-actions">
            ${nextButton}
            <button type="button" class="pipeline-mark-lost" data-action="move-lost" data-lead-id="${lead.id}">Lost</button>
        </div>`;
    }

    return nextButton;
}

function renderLead(lead, stage) {
    const previous = previousStageFor(stage.code);
    const contact = lead.phone || lead.email || 'No contact';
    const owner = lead.assigned_to_name || lead.owner_name || lead.assigned_to || 'Unassigned';
    const budget = lead.budget_max || lead.budget_min;

    return `
        <article class="pipeline-lead-card">
            <div class="pipeline-lead-top">
                <div class="pipeline-prospect">
                    <div class="pipeline-avatar-circle">${esc(initials(lead.full_name))}</div>
                    <div class="pipeline-prospect-copy">
                        <div class="pipeline-prospect-name">${esc(lead.full_name || '-')}</div>
                        <div class="pipeline-prospect-contact">${esc(contact)}</div>
                        <span class="pipeline-source">${esc(lead.lead_source || 'Website')}</span>
                    </div>
                </div>

                <div class="pipeline-actions">
                    <button type="button" class="pipeline-more" data-menu-button="${lead.id}" aria-label="More actions">⋮</button>
                    <div class="pipeline-menu" id="pipelineMenu_${lead.id}">
                        <button type="button" data-action="edit" data-lead-id="${lead.id}">✎ Edit</button>
                        <button type="button" data-action="view-profile" data-lead-id="${lead.id}">↗ View profile</button>
                        ${previous ? `
                            <button type="button" class="revert" data-action="move-previous" data-lead-id="${lead.id}" data-stage-code="${esc(stage.code)}">
                                ↶ Revert to ${esc(previous.name || titleCase(previous.code))}
                            </button>
                        ` : ''}
                    </div>
                </div>
            </div>

            <div class="pipeline-lead-grid">
                <div class="pipeline-lead-field">
                    <span class="pipeline-lead-label">Requirement</span>
                    <div class="pipeline-requirement-main">${esc(requirementMain(lead))}</div>
                    <div class="pipeline-requirement-sub">${esc(requirementSub(lead))}</div>
                </div>

                <div class="pipeline-lead-field">
                    <span class="pipeline-lead-label">Budget</span>
                    <div class="pipeline-budget">${money(budget, lead.currency || 'AED')}</div>
                </div>

                <div class="pipeline-lead-field">
                    <span class="pipeline-lead-label">Owner</span>
                    <div class="pipeline-owner-value">${esc(owner)}</div>
                </div>

                <div class="pipeline-lead-field">
                    <span class="pipeline-lead-label">Score</span>
                    <span class="pipeline-score">${esc(lead.score ?? 0)}</span>
                </div>
            </div>

            <div class="pipeline-lead-footer">
                <div class="pipeline-lead-stage-tag ${cssStage(stage.code)}">${esc(stage.name || titleCase(stage.code))}</div>
                ${renderNextButton(lead, stage)}
            </div>
        </article>
    `;
}

function renderStage(stage, index) {
    const leads = Array.isArray(stage.leads) ? stage.leads : [];
    const code = String(stage.code || '').toUpperCase();
    return `
        <button type="button" class="pipeline-stage-tile ${cssStage(code)}" data-open-stage="${esc(code)}" aria-label="View ${esc(stage.name || titleCase(code))} stage, ${leads.length} leads">
          <div class="pipeline-tile-top"><span class="pipeline-tile-number">${String(index + 1).padStart(2,'0')}</span><span class="pipeline-tile-arrow" aria-hidden="true">↗</span></div>
          <h3>${esc(stage.name || titleCase(code))}</h3>
          <div class="pipeline-tile-bottom"><strong>${leads.length}</strong><span>${leads.length === 1 ? 'Lead' : 'Leads'}</span></div>
        </button>`;
}

function renderStageLeadRow(lead, stage) {
    const previous = previousStageFor(stage.code);
    const contact = lead.phone || lead.email || 'No contact';
    const owner = lead.assigned_to_name || lead.owner_name || lead.assigned_to || 'Unassigned';
    const budget = lead.budget_max || lead.budget_min;
    return `
      <tr>
        <td><div class="pipeline-row-customer"><span class="pipeline-avatar-circle">${esc(initials(lead.full_name))}</span><div><strong>${esc(lead.full_name || 'Website Visitor')}</strong><small>${esc(contact)}</small><span>${esc(lead.lead_source || 'Website')}</span></div></div></td>
        <td><strong>${esc(requirementMain(lead))}</strong><small>${esc(requirementSub(lead))}</small></td>
        <td class="pipeline-row-budget">${money(budget, lead.currency || 'AED')}</td>
        <td>${esc(owner)}</td>
        <td><span class="pipeline-score">${esc(lead.score ?? 0)}</span></td>
        <td><div class="pipeline-row-actions">
          <div class="pipeline-actions">
            <button type="button" class="pipeline-more" data-menu-button="${lead.id}" aria-label="More actions for ${esc(lead.full_name || 'lead')}">⋮</button>
            <div class="pipeline-menu" id="pipelineMenu_${lead.id}">
              <button type="button" data-action="edit" data-lead-id="${lead.id}">✎ Edit</button>
              <button type="button" data-action="view-profile" data-lead-id="${lead.id}">↗ View profile</button>
              ${previous ? `<button type="button" class="revert" data-action="move-previous" data-lead-id="${lead.id}" data-stage-code="${esc(stage.code)}">↶ Revert to ${esc(previous.name || titleCase(previous.code))}</button>` : ''}
            </div>
          </div>
          ${renderNextButton(lead, stage)}
        </div></td>
      </tr>`;
}

function renderStagePage() {
    if (!stagePageCode || !stagePageLeads) return;
    const stage = currentStages.find((item) => String(item.code || '').toUpperCase() === stagePageCode);
    if (!stage) {
        if (stagePageTitle) stagePageTitle.textContent = 'Pipeline stage not found';
        if (stagePageSummary) stagePageSummary.textContent = 'This stage is no longer available.';
        stagePageLeads.innerHTML = '<div class="pipeline-empty-state">Return to the Opportunity Pipeline and choose an available stage.</div>';
        return;
    }

    const query = String(stagePageSearch?.value || '').trim().toLowerCase();
    const purpose = String(stagePagePurpose?.value || 'ALL').toUpperCase();
    const leads = (Array.isArray(stage.leads) ? stage.leads : []).filter((lead) => (
        leadMatchesSearch(lead, query) && leadMatchesPurpose(lead, purpose)
    ));
    const pageCount = Math.max(1, Math.ceil(leads.length / stagePageSize));
    stagePageNumber = Math.min(stagePageNumber, pageCount);
    const pageStart = (stagePageNumber - 1) * stagePageSize;
    const pageLeads = leads.slice(pageStart, pageStart + stagePageSize);
    const stageName = stage.name || titleCase(stage.code);
    if (stagePageTitle) stagePageTitle.textContent = stageName;
    if (stagePageSummary) {
        stagePageSummary.textContent = `${leads.length} ${leads.length === 1 ? 'opportunity' : 'opportunities'} in ${stageName}`;
    }
    if (!leads.length) {
        stagePageLeads.innerHTML = '<div class="pipeline-empty-state">No opportunities match this stage and search.</div>';
        return;
    }

    const firstVisible = pageStart + 1;
    const lastVisible = Math.min(pageStart + stagePageSize, leads.length);
    stagePageLeads.innerHTML = `
        <div class="pipeline-stage-card-grid">${pageLeads.map((lead) => renderLead(lead, stage)).join('')}</div>
        <nav class="pipeline-stage-pagination" aria-label="Stage lead pages">
            <span class="pipeline-stage-page-count">Showing ${firstVisible}–${lastVisible} of ${leads.length}</span>
            <div class="pipeline-stage-page-controls">
                <button type="button" data-stage-page="${stagePageNumber - 1}" ${stagePageNumber <= 1 ? 'disabled' : ''} aria-label="Previous page">Previous</button>
                <span>Page ${stagePageNumber} of ${pageCount}</span>
                <button type="button" data-stage-page="${stagePageNumber + 1}" ${stagePageNumber >= pageCount ? 'disabled' : ''} aria-label="Next page">Next</button>
            </div>
        </nav>`;
}

function openStage(stageCode) {
    const stage = filteredStages().find(s => String(s.code).toUpperCase() === stageCode);
    if (!stage || !modal || !modalContent) return;
    openStageCode = stageCode;
    const leads = Array.isArray(stage.leads) ? stage.leads : [];
    modalTitle.textContent = stage.name || titleCase(stage.code);
    modalSubtitle.textContent = `${leads.length} ${leads.length === 1 ? 'lead' : 'leads'} in this stage`;
    modalContent.innerHTML = leads.length
        ? `<div class="pipeline-modal-leads">${leads.map(lead => renderLead(lead, stage)).join('')}</div>`
        : `<div class="pipeline-empty-state">There are no leads in this stage for the current filters.</div>`;
    modal.hidden = false;
    document.body.classList.add('pipeline-modal-open');
    modalClose?.focus();
}

function closeStage() {
    if (!modal) return;
    modal.hidden = true;
    openStageCode = null;
    document.body.classList.remove('pipeline-modal-open');
}

function renderSearchRow(lead, stage) {
    const contact = esc(lead.phone || lead.email || 'No contact');
    const owner = esc(lead.assigned_to_name || lead.owner_name || lead.assigned_to || 'Unassigned');
    const stageName = esc(stage.name || titleCase(stage.code));
    const budget = lead.budget_max ?? lead.budget_min;
    const name = esc(lead.full_name || 'Website Visitor');
    return `<tr>
        <td><strong class="pipeline-result-name">${name}</strong><span class="pipeline-result-sub">${contact}</span></td>
        <td><strong>${esc(requirementMain(lead))}</strong><span class="pipeline-result-sub">${esc(requirementSub(lead))}</span></td>
        <td class="pipeline-result-budget">${money(budget, lead.currency || 'AED')}</td>
        <td><span class="pipeline-result-stage ${cssStage(stage.code)}">${stageName}</span></td>
        <td>${owner}</td>
        <td><button type="button" class="pipeline-result-open" data-open-stage="${esc(String(stage.code).toUpperCase())}" aria-label="Open ${stageName} leads">View</button></td>
    </tr>`;
}

function renderPipeline() {
    if (!board) return;
    const filters = getFilters();
    const heading = document.querySelector('#pipelineStageHeading');
    const stages = filteredStages();

    // Search results are always displayed as rows, never as filtered stage tiles.
    if (filters.search) {
        closeStage();
        heading?.classList.add('pipeline-search-active');
        const rows = stages.flatMap(stage => (stage.leads || []).map(lead => renderSearchRow(lead, stage)));
        board.classList.add('pipeline-results-mode');
        board.innerHTML = `<div class="pipeline-search-results">
          <div class="pipeline-results-header"><strong>Search results</strong><span>${rows.length} matching ${rows.length === 1 ? 'lead' : 'leads'}</span></div>
          ${rows.length ? `<div class="pipeline-results-scroll"><table class="pipeline-results-table"><thead><tr><th>Customer</th><th>Requirement</th><th>Budget</th><th>Stage</th><th>Owner</th><th>Action</th></tr></thead><tbody>${rows.join('')}</tbody></table></div>` : '<div class="pipeline-no-results">No leads match your search.</div>'}
        </div>`;
        return;
    }

    heading?.classList.remove('pipeline-search-active');
    board.classList.remove('pipeline-results-mode');
    if (!stages.length) {
        board.innerHTML = '<div class="pipeline-no-results">No pipeline stages available.</div>';
        return;
    }
    board.innerHTML = stages.map(renderStage).join('');
}

function showMessage(message, type = 'success') {
    if (!messageBox) return;

    messageBox.innerHTML = `<div class="inline-message ${type}">${esc(message)}</div>`;
    setTimeout(() => {
        messageBox.innerHTML = '';
    }, 2200);
}

function closeMenus() {
    document.querySelectorAll('.pipeline-menu.open').forEach((menu) => menu.classList.remove('open'));
}

async function moveLead(leadId, stageCode) {
    const response = await api(`/api/leads/${leadId}/stage`, {
        method: 'PATCH',
        body: JSON.stringify({ stage_code: stageCode })
    });

    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(payload.detail || 'Unable to move lead.');
    }

    return payload;
}

async function loadPipeline() {
    if (board) board.innerHTML = '<div class="pipeline-loading">Loading pipeline…</div>';

    const response = await api('/api/pipeline');
    const payload = await response.json().catch(() => ({}));

    if (!response.ok) {
        throw new Error(payload.detail || 'Unable to load pipeline.');
    }

    currentStages = Array.isArray(payload.stages) ? payload.stages : [];

    if (stagePageCode) renderStagePage();
    else renderPipeline();
    if (openStageCode) openStage(openStageCode);
}

modalClose?.addEventListener('click', closeStage);
modal?.addEventListener('click', event => { if (event.target === modal) closeStage(); });
document.addEventListener('keydown', event => { if (event.key === 'Escape' && !modal?.hidden) closeStage(); });

document.addEventListener('click', async (event) => {
    const pageButton = event.target.closest('[data-stage-page]');
    if (pageButton) {
        stagePageNumber = Number(pageButton.dataset.stagePage) || 1;
        renderStagePage();
        return;
    }
    const stageTile = event.target.closest('[data-open-stage]');
    if (stageTile) {
        window.location.href = `/t/${encodeURIComponent(slug)}/pipeline/stage/${encodeURIComponent(stageTile.dataset.openStage)}`;
        return;
    }
    const menuButton = event.target.closest('[data-menu-button]');
    if (menuButton) {
        const menu = document.getElementById(`pipelineMenu_${menuButton.dataset.menuButton}`);
        const open = menu?.classList.contains('open');
        closeMenus();
        if (menu && !open) menu.classList.add('open');
        return;
    }

    const actionButton = event.target.closest('[data-action]');
    if (!actionButton) {
        if (!event.target.closest('.pipeline-menu')) closeMenus();
        return;
    }

    const action = actionButton.dataset.action;
    const leadId = actionButton.dataset.leadId;
    const stageCode = actionButton.dataset.stageCode;

    try {
        if (action === 'move-next') {
            const next = nextStageFor(stageCode);
            if (!next) return;
            await moveLead(leadId, next.code);
            showMessage(`Lead moved to ${next.name}.`);
            await loadPipeline();
        } else if (action === 'move-lost') {
            await moveLead(leadId, 'LOST');
            showMessage('Lead marked as lost.');
            await loadPipeline();
        } else if (action === 'move-won') {
            await moveLead(leadId, 'WON');
            showMessage('Lead marked as won.');
            await loadPipeline();
        } else if (action === 'move-previous') {
            const previous = previousStageFor(stageCode);
            if (!previous) return;
            await moveLead(leadId, previous.code);
            showMessage(`Lead moved back to ${previous.name}.`);
            await loadPipeline();
        } else if (action === 'reopen') {
            await moveLead(leadId, 'NEW');
            showMessage('Lead reopened in New.');
            await loadPipeline();
        } else if (action === 'edit') {
            window.location.href = `/t/${slug}/leads?edit=${encodeURIComponent(leadId)}`;
        } else if (action === 'view-profile') {
            window.location.href = `/t/${slug}/leads?view=${encodeURIComponent(leadId)}`;
        }
    } catch (error) {
        console.error(error);
        showMessage(error.message || 'Unable to update pipeline.', 'error');
    } finally {
        closeMenus();
    }
});

refreshButton?.addEventListener('click', async () => {
    try {
        await loadPipeline();
        showMessage('Pipeline refreshed.');
    } catch (error) {
        console.error(error);
        showMessage(error.message || 'Unable to refresh pipeline.', 'error');
    }
});

stagePageRefresh?.addEventListener('click', async () => {
    try {
        await loadPipeline();
        showMessage('Pipeline refreshed.');
    } catch (error) {
        console.error(error);
        showMessage(error.message || 'Unable to refresh pipeline.', 'error');
    }
});

stagePageSearch?.addEventListener('input', () => { stagePageNumber = 1; renderStagePage(); });
stagePagePurpose?.addEventListener('change', () => { stagePageNumber = 1; renderStagePage(); });

searchInput?.addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(renderPipeline, 150);
});

purposeFilter?.addEventListener('change', () => { closeStage(); renderPipeline(); });

clearFiltersButton?.addEventListener('click', () => {
    if (searchInput) searchInput.value = '';
    if (purposeFilter) purposeFilter.value = 'ALL';
    renderPipeline();
    if (openStageCode) openStage(openStageCode);
    searchInput?.focus();
});

document.querySelector('#logoutButton')?.addEventListener('click', async () => {
    const response = await api('/api/auth/logout', { method: 'POST' });
    const payload = await response.json();
    window.location.href = payload.redirect;
});

if (stagePageCode) {
    window.addEventListener('pageshow', () => window.scrollTo(0, 0), { once: true });
}

loadPipeline().catch((error) => {
    console.error(error);
    if (stagePageCode && stagePageLeads) stagePageLeads.innerHTML = `<div class="inline-message error">${esc(error.message || 'Unable to load pipeline.')}</div>`;
    else if (board) board.innerHTML = `<div class="inline-message error">${esc(error.message || 'Unable to load pipeline.')}</div>`;
});
