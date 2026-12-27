function dedupeSidebarNavigation() {
  const seen =
    new Set();

  document
    .querySelectorAll(
      '.sidebar .nav-list a.nav-item[href]'
    )
    .forEach(link => {
      const key =
        String(
          link.getAttribute(
            'href'
          )
          || ''
        ).trim();

      if (!key) {
        return;
      }

      if (seen.has(key)) {
        link.remove();
        return;
      }

      seen.add(key);
    });
}

dedupeSidebarNavigation();

const slug = document.body.dataset.tenantSlug;

const api = (p, o = {}) =>
  fetch(`/t/${slug}${p}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(o.headers || {})
    },
    ...o
  });

const esc = v =>
  String(v ?? '').replace(
    /[&<>"]/g,
    m => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;'
    }[m])
  );

const errBox = document.querySelector('#brainChatError');

let settings = {};
let websiteSessionId = null;
let websiteSessionToken = null;
let websiteVisitorId = null;

const storageKey = `agentos.websiteBrain.${slug}`;

// Keep the chat prominent on phones; memory and provider controls remain
// available in expandable panels beneath it.
const brainSidebarPanels = [
  document.querySelector('#brainMemoryPanel'),
  document.querySelector('#brainSettingsPanel')
].filter(Boolean);
const brainNarrowLayout = window.matchMedia('(max-width: 760px)');
function syncBrainSidebarPanels(event = brainNarrowLayout) {
  brainSidebarPanels.forEach(panel => {
    panel.open = !event.matches;
  });
}
syncBrainSidebarPanels();
brainNarrowLayout.addEventListener?.('change', syncBrainSidebarPanels);


// ============================================================
// Helpers
// ============================================================

function errorMessage(text) {
  errBox.innerHTML = text
    ? `<div class="inline-message error">${esc(text)}</div>`
    : '';
}

function settingsMessage(text, type = 'success') {
  document.querySelector('#brainSettingsMessage').innerHTML =
    text
      ? `<div class="inline-message ${type}">${esc(text)}</div>`
      : '';
}

function fmtTime(value = null) {
  const d = value ? new Date(value) : new Date();

  if (Number.isNaN(d.getTime())) {
    return '';
  }

  return d.toLocaleTimeString(
    [],
    {
      hour: '2-digit',
      minute: '2-digit'
    }
  );
}

function saveWebsiteSession() {
  localStorage.setItem(
    storageKey,
    JSON.stringify({
      session_id: websiteSessionId,
      session_token: websiteSessionToken,
      visitor_id: websiteVisitorId
    })
  );
}

function loadStoredWebsiteSession() {
  try {
    return JSON.parse(
      localStorage.getItem(storageKey) || 'null'
    );
  } catch {
    return null;
  }
}

function clearStoredWebsiteSession() {
  localStorage.removeItem(storageKey);
  websiteSessionId = null;
  websiteSessionToken = null;
  websiteVisitorId = null;
}


function shortId(value) {
  const text =
    String(value || '');

  if (!text) {
    return '—';
  }

  return text.length > 12
    ? `${text.slice(0, 8)}…`
    : text;
}

function prettyFieldName(key) {
  const labels = {
    intent: 'Intent',
    purpose: 'Purpose',
    area: 'Area',
    community: 'Community',
    building: 'Building',
    property_type: 'Property type',
    bedrooms: 'Bedrooms',
    bathrooms: 'Bathrooms',
    budget_min: 'Budget from',
    budget_max: 'Budget up to',
    furnishing: 'Furnishing',
    customer_name: 'Customer name',
    customer_phone: 'Phone',
    customer_email: 'Email'
  };

  if (labels[key]) {
    return labels[key];
  }

  return String(key || '')
    .replaceAll('_', ' ')
    .replace(
      /\b\w/g,
      char =>
        char.toUpperCase()
    );
}

function prettyFieldValue(key, value) {
  if (
    value == null ||
    value === ''
  ) {
    return '—';
  }

  if (typeof value === 'object') {
    return '—';
  }

  if (key === 'customer_name' && (/\d/.test(String(value)) || /\bAED\b/i.test(String(value)))) {
    return '—';
  }

  if (key === 'bedrooms') {
    return `${value} bedroom${
      Number(value) === 1
        ? ''
        : 's'
    }`;
  }

  if (key === 'bathrooms') {
    return `${value} bathroom${
      Number(value) === 1
        ? ''
        : 's'
    }`;
  }

  if (
    key === 'budget_min' ||
    key === 'budget_max'
  ) {
    const n =
      Number(value);

    if (!Number.isNaN(n)) {
      return `${new Intl.NumberFormat(
        [],
        {
          maximumFractionDigits: 0
        }
      ).format(n)} AED`;
    }
  }

  if (typeof value === 'boolean') {
    return value
      ? 'Yes'
      : 'No';
  }

  return String(value)
    .replaceAll('_', ' ');
}

function updateFlowStatus(data = {}) {
  const sessionEl =
    document.querySelector('#brainSessionState');

  const outcomeEl =
    document.querySelector('#brainOutcomeState');

  const leadEl =
    document.querySelector('#brainLeadState');

  if (sessionEl) {
    sessionEl.textContent =
      data.status ||
      (websiteSessionId ? 'ACTIVE' : 'Not started');
  }

  if (outcomeEl) {
    outcomeEl.textContent =
      data.outcome_status ||
      data.conversation_outcome ||
      'CONTINUE';

    outcomeEl.dataset.state =
      (
        data.outcome_status ||
        data.conversation_outcome ||
        'CONTINUE'
      ).toLowerCase();
  }

  if (leadEl) {
    const leadId =
      data.linked_lead_id ||
      (
        data.contact_capture &&
        data.contact_capture.lead_id
      );

    leadEl.textContent =
      leadId
        ? `Linked · ${shortId(leadId)}`
        : 'Not linked';

    leadEl.dataset.linked =
      leadId ? 'true' : 'false';
  }
}

function scrollChatToBottom() {
  const box =
    document.querySelector('#brainMessages');

  if (!box) return;

  requestAnimationFrame(() => {
    box.scrollTop =
      box.scrollHeight;
  });
}


// ============================================================
// Chat rendering
// ============================================================

function addMessage(
  role,
  text,
  createdAt = null
) {
  if (!text) return;

  const box =
    document.querySelector('#brainMessages');

  if (
    box.querySelector('.brain-welcome')
  ) {
    box.innerHTML = '';
  }

  const uiRole =
    role === 'CUSTOMER' ||
    role === 'customer'
      ? 'customer'
      : 'assistant';

  const row =
    document.createElement('div');

  row.className =
    `brain-message-row ${uiRole}`;

  const label =
    uiRole === 'customer'
      ? 'You'
      : 'Assistant';

  const avatar =
    uiRole === 'customer'
      ? 'Y'
      : 'A';

  row.innerHTML =
    `<div class="brain-message-lane ${uiRole}">
      <div class="brain-row-avatar ${uiRole}">${avatar}</div>
      <div class="brain-message-shell ${uiRole}">
        <div class="brain-message-topline ${uiRole}">
          <span class="brain-message-label">${label}</span>
          <span class="brain-message-time-inline">${fmtTime(createdAt)}</span>
        </div>
        <div class="brain-message ${uiRole}">
          <div class="brain-message-text">${esc(text)}</div>
        </div>
      </div>
    </div>`;

  box.appendChild(row);

  scrollChatToBottom();
}

function addThinking() {
  const box =
    document.querySelector('#brainMessages');

  if (
    box.querySelector('.brain-welcome')
  ) {
    box.innerHTML = '';
  }

  document
    .querySelector('#brainThinking')
    ?.remove();

  const row =
    document.createElement('div');

  row.id = 'brainThinking';

  row.className =
    'brain-message-row assistant';

  row.innerHTML =
    `<div class="brain-message-lane assistant">
      <div class="brain-row-avatar assistant">A</div>
      <div class="brain-message-shell assistant">
        <div class="brain-message-topline assistant">
          <span class="brain-message-label">Assistant</span>
          <span class="brain-message-time-inline">Typing…</span>
        </div>
        <div class="brain-thinking">
          <i></i><i></i><i></i>
        </div>
      </div>
    </div>`;

  box.appendChild(row);

  scrollChatToBottom();
}

function removeThinking() {
  document
    .querySelector('#brainThinking')
    ?.remove();
}

function renderMemory(state) {
  const el =
    document.querySelector(
      '#brainMemory'
    );

  if (!el) {
    return;
  }

  const source =
    state && typeof state === 'object'
      ? state
      : {};

  const system =
    (
      source._system &&
      typeof source._system === 'object'
    )
      ? source._system
      : {};

  const requirementKeys = [
    'intent',
    'purpose',
    'area',
    'community',
    'building',
    'property_type',
    'bedrooms',
    'bathrooms',
    'budget_min',
    'budget_max',
    'furnishing'
  ];

  const contactKeys = [
    'customer_name',
    'customer_phone',
    'customer_email'
  ];

  // Malformed provider values must not appear as repeated or corrupted
  // memory cards. Existing persisted values are ignored in display until
  // corrected by a fresh, validated conversation turn.
  const validMemoryValue = (key, value) => {
    if (value === null || value === undefined || value === '') return false;
    if (typeof value === 'object') return false;
    if (key === 'customer_name' && (/\d/.test(String(value)) || /\bAED\b/i.test(String(value)))) return false;
    if (key === 'customer_phone' && !/^\+?[\d ()-]{7,20}$/.test(String(value))) return false;
    return true;
  };

  const requirements =
    requirementKeys
      .filter(
        key =>
          validMemoryValue(key, source[key])
      )
      .map(
        key => ({
          key,
          value: source[key]
        })
      );

  const contacts =
    contactKeys
      .filter(
        key =>
          validMemoryValue(key, source[key])
      )
      .map(
        key => ({
          key,
          value: source[key]
        })
      );

  const lastCount =
    Number(
      system.last_search_count || 0
    );

  const propertyIds =
    Array.isArray(
      system.last_shown_property_ids
    )
      ? system.last_shown_property_ids
      : [];

  const hasContext =
    lastCount > 0 ||
    propertyIds.length > 0;

  const conversationStage =
    String(
      system.conversation_stage ||
      (
        requirements.length
          ? 'QUALIFYING'
          : 'NEW'
      )
    )
      .replaceAll('_', ' ');

  const brainLanguage =
    String(
      system.response_language ||
      '—'
    );

  const brainScope =
    String(
      system.scope ||
      '—'
    )
      .replaceAll('_', ' ');

  if (
    !requirements.length &&
    !contacts.length &&
    !hasContext
  ) {
    el.className =
      'brain-memory-empty';

    el.innerHTML = `
      <div class="brain-memory-zero">
        <strong>No customer requirements yet</strong>
        <span>
          The Brain will update this panel as it understands the conversation.
        </span>
      </div>`;

    return;
  }

  el.className =
    'brain-memory-live';

  const chips = items =>
    items.map(
      item => `
        <div class="brain-memory-chip">
          <span>
            ${esc(
              prettyFieldName(
                item.key
              )
            )}
          </span>
          <strong>
            ${esc(
              prettyFieldValue(
                item.key,
                item.value
              )
            )}
          </strong>
        </div>`
    ).join('');

  el.innerHTML = `
    <section class="brain-memory-section">
      <div class="brain-memory-section-title">
        Conversation journey
      </div>
      <div class="brain-memory-stage-row">
        <div class="brain-memory-stage">
          <span class="brain-memory-stage-dot"></span>
          <strong>${esc(conversationStage)}</strong>
        </div>

        <div class="brain-memory-runtime-pill">
          <span>Language</span>
          <strong>${esc(brainLanguage)}</strong>
        </div>

        <div class="brain-memory-runtime-pill">
          <span>Scope</span>
          <strong>${esc(brainScope)}</strong>
        </div>
      </div>
    </section>

    ${
      requirements.length
        ? `
          <section class="brain-memory-section">
            <div class="brain-memory-section-title">
              Customer requirements
            </div>
            <div class="brain-memory-grid">
              ${chips(requirements)}
            </div>
          </section>`
        : ''
    }

    ${
      contacts.length
        ? `
          <section class="brain-memory-section">
            <div class="brain-memory-section-title">
              Contact identity
            </div>
            <div class="brain-memory-grid">
              ${chips(contacts)}
            </div>
          </section>`
        : ''
    }

    ${
      hasContext
        ? `
          <section class="brain-memory-section">
            <div class="brain-memory-section-title">
              Current property context
            </div>
            <div class="brain-memory-context">
              <div>
                <span>Last search</span>
                <strong>
                  ${esc(
                    lastCount ||
                    propertyIds.length
                  )} matching ${
                    (
                      lastCount ||
                      propertyIds.length
                    ) === 1
                      ? 'property'
                      : 'properties'
                  }
                </strong>
              </div>
              <div>
                <span>Conversation context</span>
                <strong>
                  ${esc(propertyIds.length)} ${
                    propertyIds.length === 1
                      ? 'property'
                      : 'properties'
                  } remembered
                </strong>
              </div>
            </div>
          </section>`
        : ''
    }
  `;
}


function autoSizeInput() {
  const input = document.querySelector('#brainInput');
  if (!input) return;
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight, 140) + 'px';
}


function moneyText(card) {
  if (
    card.price == null ||
    card.price === ''
  ) {
    return 'Price on request';
  }

  return `${
    card.currency || 'AED'
  } ${Number(
    card.price
  ).toLocaleString(
    undefined,
    {
      maximumFractionDigits: 2
    }
  )}`;
}

function propertyLocation(card) {
  return [
    card.building,
    card.community,
    card.area
  ]
    .filter(Boolean)
    .filter(
      (value, index, all) =>
        all.findIndex(
          item =>
            String(item).toLowerCase() ===
            String(value).toLowerCase()
        ) === index
    )
    .join(' · ');
}

function showBrainMediaLightbox(
  url,
  type = 'IMAGE'
) {
  let modal =
    document.getElementById(
      'brainMediaLightbox'
    );

  if (!modal) {
    modal =
      document.createElement(
        'div'
      );

    modal.id =
      'brainMediaLightbox';

    modal.className =
      'brain-media-lightbox';

    modal.innerHTML = `
      <button
        class="brain-media-lightbox-close"
        type="button">
        Close
      </button>
      <div class="brain-media-lightbox-body"></div>`;

    document.body.appendChild(
      modal
    );

    modal
      .querySelector(
        '.brain-media-lightbox-close'
      )
      .addEventListener(
        'click',
        () =>
          modal.classList.remove(
            'open'
          )
      );

    modal.addEventListener(
      'click',
      event => {
        if (
          event.target ===
          modal
        ) {
          modal.classList.remove(
            'open'
          );
        }
      }
    );
  }

  const body =
    modal.querySelector(
      '.brain-media-lightbox-body'
    );

  if (
    String(type)
      .toUpperCase()
    === 'VIDEO'
  ) {
    body.innerHTML = `
      <video
        controls
        autoplay
        src="${esc(url)}">
      </video>`;
  } else {
    body.innerHTML = `
      <img
        src="${esc(url)}"
        alt="Property media">`;
  }

  modal.classList.add(
    'open'
  );
}

function normalizedMediaType(value) {
  return String(
    value || ''
  ).toUpperCase();
}

function mediaTypeIcon(type) {
  const normalized =
    normalizedMediaType(type);

  if (normalized === 'IMAGE') return '▣';
  if (normalized === 'VIDEO') return '▶';
  if (normalized === 'FLOORPLAN') return '⌗';
  if (normalized === 'BROCHURE') return '▤';

  return '↗';
}

function openBrainDocument(url) {
  window.open(
    url,
    '_blank',
    'noopener'
  );
}

function addBrainUiPayload(payload) {
  if (
    !payload ||
    !Array.isArray(payload.cards) ||
    !payload.cards.length
  ) {
    return;
  }

  const box =
    document.querySelector(
      '#brainMessages'
    );

  if (!box) {
    return;
  }

  const wrapper =
    document.createElement(
      'div'
    );

  if (
    payload.kind ===
    'property_location'
  ) {
    wrapper.className =
      'brain-location-results';

    wrapper.innerHTML =
      payload.cards
        .map(
          card => {
            const details = [
              card.building,
              card.community,
              card.area
            ]
              .filter(Boolean)
              .map(esc)
              .join(' · ');

            return `
              <article class="brain-location-card">
                <div class="brain-location-card-head">
                  <div>
                    <span class="brain-property-reference">
                      ${esc(card.reference_number || '')}
                    </span>
                    <h4>${esc(card.title || 'Property location')}</h4>
                    <p>${details || 'Exact stored coordinates'}</p>
                  </div>
                </div>

                <a
                  class="brain-location-map-link"
                  href="${esc(card.open_url || '#')}"
                  target="_blank"
                  rel="noopener"
                  aria-label="Open exact property location">
                  <div class="brain-location-map">
                    <iframe
                      src="${esc(card.embed_url || '')}"
                      title="Property map"
                      loading="lazy"
                      tabindex="-1"
                      aria-hidden="true"
                      referrerpolicy="no-referrer-when-downgrade">
                    </iframe>
                    <div class="brain-location-map-overlay">
                      <span>Open exact location</span>
                    </div>
                  </div>
                </a>

                <div class="brain-location-footer">
                  <span>
                    ${esc(card.latitude)} , ${esc(card.longitude)}
                  </span>
                  <a
                    href="${esc(card.open_url || '#')}"
                    target="_blank"
                    rel="noopener">
                    Open exact location
                  </a>
                </div>
              </article>`;
          }
        )
        .join('');

    box.appendChild(
      wrapper
    );

    box.scrollTop =
      box.scrollHeight;

    return;
  }

  const isMediaOnly =
    payload.kind ===
    'property_media';

  wrapper.className =
    isMediaOnly
      ? 'brain-media-results'
      : 'brain-property-results';

  wrapper.innerHTML =
    payload.cards
      .map(
        card => {
          const media =
            Array.isArray(
              card.media
            )
              ? card.media
              : [];

          const images =
            media.filter(
              item =>
                normalizedMediaType(
                  item.media_type
                ) === 'IMAGE'
            );

          const videos =
            media.filter(
              item =>
                normalizedMediaType(
                  item.media_type
                ) === 'VIDEO'
            );

          const documents =
            media.filter(
              item =>
                ![
                  'IMAGE',
                  'VIDEO'
                ].includes(
                  normalizedMediaType(
                    item.media_type
                  )
                )
            );

          const primary =
            card.primary_image_url ||
            images[0]?.url ||
            null;

          const location =
            propertyLocation(
              card
            );

          const facts = [
            card.bedrooms != null
              ? `${card.bedrooms} bed`
              : null,
            card.bathrooms != null
              ? `${card.bathrooms} bath`
              : null,
            card.property_type ||
              null
          ]
            .filter(Boolean)
            .join(' · ');

          const hero =
            primary
              ? `
                <button
                  class="brain-property-image"
                  type="button"
                  data-media-url="${esc(primary)}"
                  data-media-type="IMAGE">
                  <img
                    src="${esc(primary)}"
                    alt="${esc(card.title || 'Property')}"
                    loading="lazy"
                    onerror="this.closest('.brain-property-image').classList.add('media-load-error')">
                  <span class="brain-image-zoom">
                    View image
                  </span>
                </button>`
              : (
                  videos[0]
                    ? `
                      <button
                        class="brain-property-image video"
                        type="button"
                        data-media-url="${esc(videos[0].url)}"
                        data-media-type="VIDEO">
                        <span class="brain-video-play">▶</span>
                        <small>Play video</small>
                      </button>`
                    : `
                      <div class="brain-property-image empty">
                        <span>⌂</span>
                        <small>No image available</small>
                      </div>`
                );

          const mediaGrid =
            media
              .slice(
                0,
                isMediaOnly
                  ? 12
                  : 5
              )
              .map(
                item => {
                  const type =
                    normalizedMediaType(
                      item.media_type
                    );

                  if (type === 'IMAGE') {
                    return `
                      <button
                        class="brain-media-tile image"
                        type="button"
                        data-media-url="${esc(item.url)}"
                        data-media-type="IMAGE">
                        <img
                          src="${esc(item.url)}"
                          alt="${esc(item.caption || 'Property image')}"
                          loading="lazy">
                        ${
                          item.caption
                            ? `<span>${esc(item.caption)}</span>`
                            : ''
                        }
                      </button>`;
                  }

                  if (type === 'VIDEO') {
                    return `
                      <button
                        class="brain-media-tile file"
                        type="button"
                        data-media-url="${esc(item.url)}"
                        data-media-type="VIDEO">
                        <strong>▶</strong>
                        <span>${esc(item.caption || 'Video')}</span>
                      </button>`;
                  }

                  return `
                    <button
                      class="brain-media-tile file"
                      type="button"
                      data-document-url="${esc(item.url)}">
                      <strong>
                        ${mediaTypeIcon(type)}
                      </strong>
                      <span>
                        ${esc(
                          item.caption ||
                          (
                            type === 'FLOORPLAN'
                              ? 'Floorplan'
                              : type === 'BROCHURE'
                                ? 'Brochure'
                                : 'Document'
                          )
                        )}
                      </span>
                    </button>`;
                }
              )
              .join('');

          if (isMediaOnly) {
            return `
              <article class="brain-media-gallery-card">
                <div class="brain-media-gallery-head">
                  <div>
                    <span class="brain-property-reference">
                      ${esc(card.reference_number || '')}
                    </span>
                    <h4>
                      ${esc(card.title || 'Property media')}
                    </h4>
                  </div>
                  <span class="brain-media-count-badge">
                    ${esc(media.length)} ${
                      media.length === 1
                        ? 'file'
                        : 'files'
                    }
                  </span>
                </div>

                ${
                  mediaGrid
                    ? `
                      <div class="brain-media-grid">
                        ${mediaGrid}
                      </div>`
                    : `
                      <div class="brain-media-empty">
                        No media is attached to this property.
                      </div>`
                }
              </article>`;
          }

          return `
            <article class="brain-property-card">
              ${hero}

              <div class="brain-property-card-body">
                <div class="brain-property-card-top">
                  <span class="brain-property-reference">
                    ${esc(card.reference_number || '')}
                  </span>

                  <span class="brain-property-purpose">
                    ${esc(card.purpose || '')}
                  </span>
                </div>

                <h4>
                  ${esc(card.title || 'Property')}
                </h4>

                <div class="brain-property-location">
                  ${esc(
                    location ||
                    'Location not specified'
                  )}
                </div>

                <div class="brain-property-facts">
                  ${esc(facts)}
                </div>

                <div class="brain-property-price">
                  ${esc(moneyText(card))}
                </div>

                ${
                  mediaGrid
                    ? `
                      <div class="brain-property-mini-media">
                        ${mediaGrid}
                      </div>`
                    : ''
                }

                <div class="brain-property-card-footer">
                  <span>
                    ${esc(card.media_count || 0)} media ${
                      Number(card.media_count || 0) === 1
                        ? 'file'
                        : 'files'
                    }
                  </span>
                </div>
              </div>
            </article>`;
        }
      )
      .join('');

  wrapper
    .querySelectorAll(
      '[data-media-url]'
    )
    .forEach(
      button => {
        button.addEventListener(
          'click',
          () => {
            showBrainMediaLightbox(
              button.dataset.mediaUrl,
              button.dataset.mediaType
            );
          }
        );
      }
    );

  wrapper
    .querySelectorAll(
      '[data-document-url]'
    )
    .forEach(
      button => {
        button.addEventListener(
          'click',
          () => {
            openBrainDocument(
              button.dataset.documentUrl
            );
          }
        );
      }
    );

  box.appendChild(
    wrapper
  );

  scrollChatToBottom();
}


// ============================================================
// Website Brain session
// ============================================================


async function exportWebsiteConversation(format = 'txt') {
  if (
    !websiteSessionId ||
    !websiteSessionToken
  ) {
    errorMessage(
      'There is no active conversation to export.'
    );

    return;
  }

  try {
    const r = await api(
      `/api/website-brain/${websiteSessionId}/export?format=${encodeURIComponent(format)}`,
      {
        method: 'GET',
        headers: {
          'X-AgentOS-Session-Token':
            websiteSessionToken
        }
      }
    );

    if (!r.ok) {
      const d =
        await r
          .json()
          .catch(() => ({}));

      throw new Error(
        d.detail ||
        'Unable to export Website Brain conversation.'
      );
    }

    const blob =
      await r.blob();

    const disposition =
      r.headers.get(
        'Content-Disposition'
      ) || '';

    const match =
      disposition.match(
        /filename="?([^"]+)"?/i
      );

    const filename =
      match?.[1]
      || `agentos-brain-${websiteSessionId}.${format}`;

    const url =
      URL.createObjectURL(
        blob
      );

    const link =
      document.createElement(
        'a'
      );

    link.href =
      url;

    link.download =
      filename;

    document.body.appendChild(
      link
    );

    link.click();
    link.remove();

    URL.revokeObjectURL(
      url
    );

  } catch (e) {
    errorMessage(
      e.message ||
      'Unable to export Website Brain conversation.'
    );
  }
}



async function createWebsiteSession(identity) {
  const r = await api(
    '/api/website-brain/session',
    {
      method: 'POST',
      body: JSON.stringify({ identity })
    }
  );

  const d =
    await r
      .json()
      .catch(() => ({}));

  if (!r.ok) {
    throw new Error(
      d.detail ||
      'Unable to create Website Brain session.'
    );
  }

  websiteSessionId =
    d.id;

  websiteSessionToken =
    d.session_token;

  websiteVisitorId =
    d.visitor_id;

  saveWebsiteSession();

  return d;
}

window.AgentOSStartBrainWithIdentity = async identity => {
  clearStoredWebsiteSession();
  const result = await createWebsiteSession(identity);
  const box = document.querySelector('#brainMessages');
  if (box) box.innerHTML = '';
  await restoreWebsiteConversation();
  return result;
};

async function getWebsiteSession() {
  if (
    !websiteSessionId ||
    !websiteSessionToken
  ) {
    throw new Error(
      'Website Brain session is not initialized.'
    );
  }

  const r = await api(
    `/api/website-brain/${websiteSessionId}`,
    {
      method: 'GET',
      headers: {
        'X-AgentOS-Session-Token':
          websiteSessionToken
      }
    }
  );

  const d =
    await r
      .json()
      .catch(() => ({}));

  if (!r.ok) {
    throw new Error(
      d.detail ||
      'Unable to load Website Brain session.'
    );
  }

  return d;
}

async function ensureWebsiteSession() {
  const stored =
    loadStoredWebsiteSession();

  if (
    stored?.session_id &&
    stored?.session_token
  ) {
    websiteSessionId =
      stored.session_id;

    websiteSessionToken =
      stored.session_token;

    websiteVisitorId =
      stored.visitor_id || null;

    try {
      return await getWebsiteSession();
    } catch {
      clearStoredWebsiteSession();
    }
  }

  throw new Error('Complete your contact details to start the chat.');
}

async function restoreWebsiteConversation() {
  try {
    const session =
      await ensureWebsiteSession();

    // Existing verified session: do not show the registration popup again.
    document.getElementById('brainIdentityGate')?.setAttribute('hidden', '');
    document.getElementById('brainInput')?.removeAttribute('disabled');

    const box =
      document.querySelector('#brainMessages');

    const messages =
      session.messages || [];

    if (messages.length) {
      box.innerHTML = '';

      for (
        const message
        of messages
      ) {
        if (
          message.role === 'CUSTOMER' ||
          message.role === 'ASSISTANT'
        ) {
          addMessage(
            message.role,
            message.content,
            message.created_at
          );

          if (
            message.role === 'ASSISTANT' &&
            message.metadata?.ui_payload
          ) {
            addBrainUiPayload(
              message.metadata.ui_payload
            );
          }
        }
      }
    }

    renderMemory(
      session.state || {}
    );

    updateFlowStatus(
      session
    );

    scrollChatToBottom();

  } catch (e) {
    // Only an unusable/missing session should require fresh registration.
    // Temporary server/network failures must not discard a saved session.
    if (!websiteSessionId || !websiteSessionToken) {
      window.AgentOSOpenBrainGate?.();
    }
    errorMessage(
      e.message ||
      'Unable to restore Website Brain conversation.'
    );
  }
}


// ============================================================
// Provider settings
// Existing admin/provider configuration remains unchanged.
// ============================================================

async function loadSettings() {
  const r =
    await api(
      '/api/brain/settings'
    );

  const d =
    await r
      .json()
      .catch(() => ({}));

  if (!r.ok) {
    settingsMessage(
      d.detail ||
      'Unable to load Brain settings.',
      'error'
    );

    return;
  }

  settings = d;

  document
    .querySelector('#brainProvider')
    .value =
      d.provider || 'ollama';

  document
    .querySelector('#brainModel')
    .value =
      d.model || '';

  document
    .querySelector('#brainOllamaUrl')
    .value =
      d.ollama_url || '';

  document
    .querySelector('#brainTemperature')
    .value =
      d.temperature ?? 0.35;

  document
    .querySelector('#brainEnabled')
    .checked =
      d.enabled !== false;

  document
    .querySelector('#brainKeyState')
    .textContent =
      d.has_api_key
        ? 'An API key is already saved.'
        : 'No API key saved.';

  document
    .querySelector('#brainModelLabel')
    .textContent =
      `${d.provider} · ${d.model}`;

  providerFields();
}

function providerFields() {
  const provider =
    document
      .querySelector('#brainProvider')
      .value;

  document
    .querySelector('#brainOllamaField')
    .hidden =
      provider !== 'ollama';

  document
    .querySelector('#brainApiKeyField')
    .hidden =
      provider === 'ollama';
}

document
  .querySelector('#brainProvider')
  .onchange = () => {
    const defaults = {
      ollama: 'qwen3:4b',
      openai: 'gpt-4o-mini',
      anthropic: 'claude-sonnet-4-6',
      gemini: 'gemini-2.5-flash'
    };

    document
      .querySelector('#brainModel')
      .value =
        defaults[
          document
            .querySelector('#brainProvider')
            .value
        ] || '';

    providerFields();
  };

document
  .querySelector('#brainSettingsForm')
  .onsubmit = async e => {
    e.preventDefault();

    const body = {
      enabled:
        document
          .querySelector('#brainEnabled')
          .checked,

      provider:
        document
          .querySelector('#brainProvider')
          .value,

      model:
        document
          .querySelector('#brainModel')
          .value,

      ollama_url:
        document
          .querySelector('#brainOllamaUrl')
          .value,

      api_key:
        document
          .querySelector('#brainApiKey')
          .value,

      temperature:
        Number(
          document
            .querySelector('#brainTemperature')
            .value || 0.35
        )
    };

    const r = await api(
      '/api/brain/settings',
      {
        method: 'PUT',
        body: JSON.stringify(body)
      }
    );

    const d =
      await r
        .json()
        .catch(() => ({}));

    if (!r.ok) {
      settingsMessage(
        d.detail ||
        'Unable to save Brain settings.',
        'error'
      );

      return;
    }

    document
      .querySelector('#brainApiKey')
      .value = '';

    settingsMessage(
      'Brain settings saved.'
    );

    await loadSettings();
  };

document
  .querySelector('#testBrainProvider')
  .onclick = async () => {
    settingsMessage(
      'Testing provider…'
    );

    const r = await api(
      '/api/brain/test-provider',
      {
        method: 'POST'
      }
    );

    const d =
      await r
        .json()
        .catch(() => ({}));

    if (!r.ok) {
      settingsMessage(
        d.detail ||
        'Provider test failed.',
        'error'
      );

      return;
    }

    settingsMessage(
      `Connected: ${d.provider} · ${d.model}`
    );
  };


// ============================================================
// Website-flow chat
// ============================================================

async function sendMessage(text) {
  const clean =
    String(
      text || ''
    ).trim();

  if (!clean) return;

  errorMessage('');

  try {
    // The session was already validated when the page restored it or when
    // the identity gate created it. Avoid reloading up to 50 messages before
    // every send; the message endpoint validates the token itself.
    if (!websiteSessionId || !websiteSessionToken) {
      await ensureWebsiteSession();
    }
  } catch (e) {
    errorMessage(
      e.message ||
      'Unable to initialize Website Brain session.'
    );

    return;
  }

  addMessage(
    'customer',
    clean
  );

  addThinking();

  const input =
    document.querySelector('#brainInput');

  input.disabled = true;

  try {
    const r = await api(
      `/api/website-brain/${websiteSessionId}/message`,
      {
        method: 'POST',
        headers: {
          'X-AgentOS-Session-Token':
            websiteSessionToken
        },
        body: JSON.stringify({
          message: clean
        })
      }
    );

    const d =
      await r
        .json()
        .catch(() => ({}));

    if (!r.ok) {
      throw new Error(
        d.detail ||
        'Unable to talk to Website Brain.'
      );
    }

    removeThinking();

    // In safe-runtime fallback the backend persists assistant_message,
    // but brain_reply may be null. Always display the saved response.
    const assistantText =
      (typeof d.brain_reply === 'string' && d.brain_reply.trim()) ||
      (typeof d.assistant_message?.content === 'string' &&
       d.assistant_message.content.trim()) ||
      '';

    if (assistantText) {
      addMessage('assistant', assistantText);
    } else {
      // Never silently swallow an accepted message with no reply.
      errorMessage('The Brain accepted your message but returned no reply. Please retry.');
      console.warn('Website Brain missing reply', {
        processing_status: d.processing_status,
        session_id: d.session_id,
        has_assistant_message: !!d.assistant_message
      });
    }

    if (d.processing_status === 'STORED_SAFE_FALLBACK_COMPLETE') {
      console.warn('Website Brain entered backend fallback; check Python server logs for the underlying exception.');
    }

    if (d.ui_payload) {
      addBrainUiPayload(
        d.ui_payload
      );
    }

    renderMemory(
      d.state || {}
    );

    updateFlowStatus(
      d
    );

    scrollChatToBottom();

    // Helpful debugging for current development stage.
    console.log(
      'Website Brain result:',
      d
    );

  } catch (e) {
    removeThinking();

    errorMessage(
      e.message ||
      'Unable to talk to Website Brain.'
    );
  } finally {
    input.disabled = false;
    input.focus();
  }
}

document
  .querySelector('#brainChatForm')
  .onsubmit = e => {
    e.preventDefault();

    const input =
      document.querySelector('#brainInput');

    const text =
      input.value;

    input.value = '';

    sendMessage(
      text
    );
  };

document
  .querySelector('#brainInput')
  .addEventListener(
    'input',
    autoSizeInput
  );

document
  .querySelector('#brainInput')
  .addEventListener(
    'keydown',
    e => {
      if (
        e.key === 'Enter' &&
        !e.shiftKey
      ) {
        e.preventDefault();

        document
          .querySelector('#brainChatForm')
          .requestSubmit();
      }
    }
  );

document
  .querySelector('.brain-suggestions')
  ?.addEventListener(
    'click',
    e => {
      const button =
        e.target.closest('button');

      if (button) {
        sendMessage(
          button.textContent
        );
      }
    }
  );

document
  .querySelector('#exportBrainSession')
  ?.addEventListener(
    'click',
    () => {
      exportWebsiteConversation(
        'txt'
      );
    }
  );

document
  .querySelector('#newBrainSession')
  ?.addEventListener('click', async () => {
    clearStoredWebsiteSession();

    renderMemory({});

    updateFlowStatus({
      status: 'ACTIVE',
      outcome_status: 'CONTINUE',
      linked_lead_id: null
    });

    document
      .querySelector('#brainMessages')
      .innerHTML =
        `<div class="brain-welcome brain-welcome-pro">
          <div class="brain-avatar large">A</div>
          <h2>New inbound Website conversation</h2>
          <p>
            Fresh session created. Start typing exactly as a website visitor would.
          </p>
        </div>`;

    errorMessage('');

    window.AgentOSOpenBrainGate?.();
  });

document
  .querySelector('#logoutButton')
  ?.addEventListener('click', async () => {
    const r = await api(
      '/api/auth/logout',
      {
        method: 'POST'
      }
    );

    const d = await r.json();

    location.href =
      d.redirect || `/t/${encodeURIComponent(slug)}/login`;
  });


// ============================================================
// Initialize page
// ============================================================

(async function initBrainPage() {
  await Promise.allSettled([
    loadSettings(),
    restoreWebsiteConversation()
  ]);
  if (!websiteSessionId || !websiteSessionToken) window.AgentOSOpenBrainGate?.();
})();

