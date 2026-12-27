(() => {
  const slug = document.body.dataset.tenantSlug;
  const base = `/t/${encodeURIComponent(slug)}/api/property-import`;
  const propertiesBase = `/t/${encodeURIComponent(slug)}/api/properties`;

  let currentBatchId = null;

  const esc = value => String(value ?? '').replace(/[&<>'"]/g, c => ({
    '&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'
  }[c]));

  function message(text, type='info') {
    const el = document.getElementById('importMessage');
    el.hidden = !text;
    el.className = `inline-message ${type}`;
    el.textContent = text || '';
  }

  function fmtDate(value) {
    if (!value) return '—';
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString();
  }

  function renderPreview(data) {
    const batch = data.batch || {};
    const items = data.items || [];
    const errors = data.errors || [];

    currentBatchId = batch.id;
    document.getElementById('previewSection').hidden = false;
    document.getElementById('previewTitle').textContent = batch.import_name || 'Validation preview';

    const completed = batch.status === 'COMPLETED';
    document.getElementById('pvTotalLabel').textContent = completed ? 'Created in database' : 'Rows in Excel';
    document.getElementById('pvTotal').textContent = completed ? (batch.imported_rows ?? 0) : (batch.total_rows ?? 0);
    document.getElementById('pvValid').textContent = batch.valid_rows ?? 0;
    document.getElementById('pvDuplicates').textContent = batch.duplicate_rows ?? 0;
    document.getElementById('pvInvalid').textContent = batch.invalid_rows ?? 0;
    document.getElementById('pvMedia').textContent = batch.total_media ?? 0;
    document.getElementById('pvUnmatched').textContent = batch.unmatched_media ?? 0;

    document.getElementById('previewRows').innerHTML = items.length
      ? items.map(item => {
        const action = String(item.action || '').toUpperCase();
        const result = item.imported_at
          ? (action === 'CREATE' ? 'CREATED' : action === 'UPDATE' ? 'UPDATED' : action)
          : (action === 'ERROR' || item.validation_status === 'INVALID'
            ? 'FAILED'
            : item.validation_status === 'SKIPPED' ? 'SKIPPED' : action || item.validation_status);
        const viewButton = item.property_id
          ? `<button type="button" class="preview-property-view" data-property-id="${esc(item.property_id)}" title="View property details and media" aria-label="View property details and media for ${esc(item.reference_number || 'row ' + item.row_number)}"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M2.5 12s3.3-6 9.5-6 9.5 6 9.5 6-3.3 6-9.5 6-9.5-6-9.5-6Z"/><circle cx="12" cy="12" r="2.7"/></svg></button>`
          : '<span class="preview-property-view-placeholder" aria-hidden="true"></span>';
        return `
          <tr>
            <td><div class="preview-row-number">${viewButton}<span>${esc(item.row_number)}</span></div></td>
            <td><strong>${esc(item.reference_number || '—')}</strong></td>
            <td>${esc(item.media_count ?? 0)}</td>
            <td>${esc(item.message || '—')}</td>
            <td><span class="action-${String(result).toLowerCase()}">${esc(result)}</span></td>
          </tr>
        `;

      }).join('')
      : '<tr><td colspan="5" class="empty-row">No rows found.</td></tr>';

    const errorBox = document.getElementById('previewErrors');
    errorBox.innerHTML = errors.length
      ? errors.map(error => `
          <div class="validation-error">
            <strong>${error.row_number ? `Row ${esc(error.row_number)}` : 'Package'}</strong><br>
            ${error.reference_number ? `${esc(error.reference_number)} · ` : ''}
            ${esc(error.error_message)}
          </div>
        `).join('')
      : '<div class="validation-ok">No blocking validation issues were found.</div>';

    const canCommit =
      batch.status === 'VALIDATED' &&
      Number(batch.valid_rows || 0) > 0;

    const commit = document.getElementById('commitImportButton');
    const stickyCommit = document.getElementById('commitImportButtonSticky');
    const openProperties = document.getElementById('openPropertiesButton');
    const commitSummary = document.getElementById('commitSummary');

    commit.disabled = !canCommit;
    stickyCommit.disabled = !canCommit;

    stickyCommit.textContent = canCommit
      ? `Import ${Number(batch.valid_rows || 0)} valid row${Number(batch.valid_rows || 0) === 1 ? '' : 's'}`
      : 'Import valid rows';

    commitSummary.textContent =
      batch.status === 'COMPLETED'
        ? `${Number(batch.imported_rows || 0)} imported · ${Number(batch.updated_rows || 0)} updated · ${Number(batch.imported_media || 0)} media file(s)`
        : `${Number(batch.valid_rows || 0)} valid row${Number(batch.valid_rows || 0) === 1 ? '' : 's'} ready to import`;

    openProperties.hidden =
      batch.status !== 'COMPLETED';
    document.getElementById('previewSection').scrollIntoView({behavior:'smooth',block:'start'});
  }

  async function openImportedProperty(propertyId) {
    const response = await fetch(`${propertiesBase}/${encodeURIComponent(propertyId)}`);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      message(data.detail || 'Unable to load property details.', 'error');
      return;
    }

    const media = data.media || [];
    const sizeUnit = data.size_unit === 'sqm' ? 'sq m' : 'sq ft';
    const purpose = String(data.purpose || '').toUpperCase();
    const details = [
      ['Reference', data.reference_number], ['Title', data.title],
      ['Purpose', purpose === 'SALE' ? 'For sale' : purpose === 'RENT' ? 'For rent' : data.purpose],
      ['Property type', data.property_type], ['Status', data.status],
      ['Area', data.area], ['Community', data.community], ['Building', data.building],
      ['Bedrooms', data.bedrooms], ['Bathrooms', data.bathrooms],
      ['Price', data.price == null ? null : `${data.currency || 'AED'} ${Number(data.price).toLocaleString()}`],
      ['Size', data.size == null ? null : `${data.size} ${sizeUnit}`], ['Furnishing', data.furnishing],
      ['Agent name', data.agent_name], ['Agent phone', data.agent_phone],
      ['Uploaded by', data.uploaded_by_name], ['Last edited by', data.updated_by_name],
      ['Latitude', data.latitude], ['Longitude', data.longitude], ['Source', data.source],
      ['Description', data.description]
    ];
    const detailsHtml = details.map(([label, value]) =>
      `<div class="import-property-detail${label === 'Description' ? ' description' : ''}"><span>${esc(label)}</span><strong>${esc(value == null || String(value).trim() === '' ? '—' : value)}</strong></div>`
    ).join('');
    const mediaHtml = media.length ? media.map(file => {
      const type = String(file.media_type || '').toUpperCase();
      const caption = file.caption || type || 'Property file';
      if (type === 'IMAGE') {
        return `<a class="import-property-media-card image" href="${esc(file.file_url)}" target="_blank" rel="noopener"><img src="${esc(file.file_url)}" alt="${esc(caption)}" loading="lazy"><span>${esc(caption)}</span></a>`;
      }
      if (type === 'VIDEO') {
        return `<div class="import-property-media-card"><video controls preload="metadata"><source src="${esc(file.file_url)}"></video><span>${esc(caption)}</span></div>`;
      }
      return `<a class="import-property-media-card file" href="${esc(file.file_url)}" target="_blank" rel="noopener"><span class="import-property-file-icon" aria-hidden="true">↗</span><strong>${esc(caption)}</strong><small>${esc(type || 'File')} · Open file</small></a>`;
    }).join('') : '<p class="import-property-no-media">No media is attached to this property.</p>';

    document.getElementById('importPropertyViewTitle').textContent = data.title || data.reference_number || 'Property details';
    document.getElementById('importPropertyViewBody').innerHTML = `
      <section class="import-property-details"><h3>Property details</h3><div class="import-property-details-grid">${detailsHtml}</div></section>
      <section class="import-property-media"><h3>Media <span>${media.length}</span></h3><div class="import-property-media-grid">${mediaHtml}</div></section>`;
    document.getElementById('importPropertyViewModal').hidden = false;
    document.body.classList.add('modal-open');
  }

  function closeImportedProperty() {
    document.getElementById('importPropertyViewModal').hidden = true;
    document.body.classList.remove('modal-open');
  }

  async function loadHistory() {
    const body = document.getElementById('importHistoryBody');
    body.innerHTML = '<tr><td colspan="9" class="empty-row">Loading history…</td></tr>';

    const response = await fetch(`${base}/history`);
    if (!response.ok) {
      body.innerHTML = '<tr><td colspan="9" class="empty-row error">Unable to load import history.</td></tr>';
      return;
    }

    const data = await response.json();
    const items = data.items || [];

    body.innerHTML = items.length
      ? items.map(row => `
        <tr class="history-row" data-id="${row.id}">
          <td><strong>${esc(row.import_name)}</strong></td>
          <td>${esc(row.original_filename)}</td>
          <td>${esc(row.total_rows)}</td>
          <td>${esc(row.imported_rows)}</td>
          <td>${esc(row.updated_rows)}</td>
          <td>${esc(row.invalid_rows)}</td>
          <td>${esc(row.imported_media)} / ${esc(row.total_media)}</td>
          <td>${esc(fmtDate(row.created_at))}</td>
          <td>
            <button type="button" class="history-file-link" title="Open updated rows for this import" aria-label="View import results for ${esc(row.original_filename)}">
              <span class="history-file-hint">View updated rows <span aria-hidden="true">↗</span></span>
            </button>
          </td>
        </tr>
      `).join('')
      : '<tr><td colspan="9" class="empty-row">No imports yet.</td></tr>';
  }

  document.getElementById('importFile').addEventListener('change', e => {
    const file = e.target.files?.[0];
    document.getElementById('selectedFileName').textContent = file
      ? `${file.name} · ${(file.size / 1024 / 1024).toFixed(2)} MB`
      : 'No file selected';
  });

  document.getElementById('propertyImportForm').addEventListener('submit', async e => {
    e.preventDefault();
    message('');

    const file = document.getElementById('importFile').files?.[0];
    const importName = document.getElementById('importName').value.trim();
    const duplicateMode = document.getElementById('duplicateMode').value;

    if (!file || !importName) {
      message('Import name and file are required.', 'error');
      return;
    }

    const button = document.getElementById('validateImportButton');
    button.disabled = true;
    button.textContent = 'Validating…';

    try {
      const form = new FormData();
      form.append('import_name', importName);
      form.append('duplicate_mode', duplicateMode);
      form.append('file', file);

      const response = await fetch(`${base}/validate`, {
        method:'POST',
        body:form
      });

      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || 'Validation failed.');

      renderPreview(data);
      message('Validation complete. Review the preview before importing.', 'success');
      loadHistory();

    } catch (error) {
      message(error.message || 'Validation failed.', 'error');
    } finally {
      button.disabled = false;
      button.textContent = 'Upload & validate';
    }
  });

  async function commitCurrentImport() {
    if (!currentBatchId) return;

    if (!confirm(
      'Import all valid rows from this validated batch into Properties?'
    )) {
      return;
    }

    const button =
      document.getElementById('commitImportButton');

    const stickyButton =
      document.getElementById('commitImportButtonSticky');

    button.disabled = true;
    stickyButton.disabled = true;

    button.textContent = 'Importing…';
    stickyButton.textContent = 'Importing…';

    try {
      const response = await fetch(
        `${base}/${encodeURIComponent(currentBatchId)}/commit`,
        {
          method:'POST'
        }
      );

      const data =
        await response.json().catch(() => ({}));

      if (!response.ok) {
        throw new Error(
          data.detail || 'Import failed.'
        );
      }

      renderPreview(data);

      message(
        'Property import completed. The rows are now available in Properties.',
        'success'
      );

      loadHistory();

    } catch (error) {
      message(
        error.message || 'Import failed.',
        'error'
      );
    }
  }

  document
    .getElementById('commitImportButton')
    .addEventListener(
      'click',
      commitCurrentImport
    );

  document
    .getElementById('commitImportButtonSticky')
    .addEventListener(
      'click',
      commitCurrentImport
    );

  document
    .getElementById('openPropertiesButton')
    .addEventListener(
      'click',
      () => {
        window.location.href =
          `/t/${encodeURIComponent(slug)}/properties`;
      }
    );

  document.getElementById('importHistoryBody').addEventListener('click', async e => {
    const fileLink = e.target.closest('.history-file-link');
    if (!fileLink) return;
    const row = fileLink.closest('.history-row');
    if (!row) return;

    const response = await fetch(`${base}/${encodeURIComponent(row.dataset.id)}`);
    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
      message(data.detail || 'Unable to open import details.', 'error');
      return;
    }

    renderPreview(data);
  });

  document.getElementById('previewRows').addEventListener('click', e => {
    const button = e.target.closest('.preview-property-view');
    if (button) openImportedProperty(button.dataset.propertyId);
  });
  document.getElementById('closeImportPropertyView').addEventListener('click', closeImportedProperty);
  document.getElementById('importPropertyViewModal').addEventListener('click', e => {
    if (e.target.id === 'importPropertyViewModal') closeImportedProperty();
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !document.getElementById('importPropertyViewModal').hidden) closeImportedProperty();
  });

  document.getElementById('refreshHistory').addEventListener('click', loadHistory);

  const duplicateHelp = {
    SKIP:
      '<strong>SKIP:</strong> If a Reference Number already exists, AgentOS leaves the existing property unchanged and imports only new properties. Existing media is also left unchanged.',
    UPDATE:
      '<strong>UPDATE:</strong> If a Reference Number already exists, AgentOS updates that property using the Excel row. Media in the uploaded ZIP is imported or replaced when the same stored filename/path is used. Existing media missing from the new ZIP is not deleted.',
    ERROR:
      '<strong>ERROR:</strong> If a Reference Number already exists, that row is marked invalid during validation and nothing for that row is imported.'
  };

  document
    .getElementById('duplicateMode')
    .addEventListener('change', event => {
      document
        .getElementById('duplicateModeHelp')
        .innerHTML =
          duplicateHelp[event.target.value] || '';
    });

  document
    .getElementById('backToPropertiesButton')
    .addEventListener('click', () => {
      window.location.href =
        `/t/${encodeURIComponent(slug)}/properties`;
    });

  document
    .getElementById('downloadTemplateButton')
    .addEventListener('click', () => {
      const input =
        document.getElementById('templateQuantity');

      const quantity =
        Number(input.value);

      if (
        !Number.isInteger(quantity) ||
        quantity < 1 ||
        quantity > 500
      ) {
        message(
          'Template quantity must be a whole number between 1 and 500.',
          'error'
        );

        input.focus();
        return;
      }

      message('');

      window.location.href =
        `${base}/template?quantity=${encodeURIComponent(quantity)}`;
    });

  document
    .getElementById('downloadTestingExampleButton')
    .addEventListener('click', () => {
      window.location.href =
        `${base}/testing-example`;
    });

  loadHistory();
})();
