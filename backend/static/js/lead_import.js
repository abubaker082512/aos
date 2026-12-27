(() => {
  const slug = encodeURIComponent(document.body.dataset.tenantSlug || '');
  const base = `/t/${slug}/api/leads/import`;
  const form = document.getElementById('leadImportForm');
  const fileInput = document.getElementById('leadImportFile');
  const previewSection = document.getElementById('leadPreviewSection');
  let hasPreview = false;
  let completed = false;

  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[char]));

  function showMessage(text, type = 'info') {
    const message = document.getElementById('leadImportMessage');
    message.hidden = !text;
    message.className = `inline-message ${type}`;
    message.textContent = text || '';
  }

  function setBusy(busy) {
    document.getElementById('previewLeadImportButton').disabled = busy;
    document.getElementById('commitLeadImportButton').disabled = busy || !hasPreview || completed;
    document.getElementById('commitLeadImportButtonSticky').disabled = busy || !hasPreview || completed;
  }

  function render(data, isComplete = false) {
    completed = isComplete;
    hasPreview = !isComplete;
    previewSection.hidden = false;
    document.getElementById('leadPreviewTitle').textContent = data.import_name || 'Review leads';
    document.getElementById('leadPreviewTotal').textContent = data.total_rows ?? 0;
    document.getElementById('leadPreviewValid').textContent = isComplete ? (data.imported_rows ?? 0) : (data.valid_rows ?? 0);
    document.getElementById('leadPreviewInvalid').textContent = data.invalid_rows ?? 0;
    const validLabel = document.querySelector('#leadPreviewValid').previousElementSibling;
    validLabel.textContent = isComplete ? 'Imported' : 'Valid';
    document.getElementById('leadPreviewRows').innerHTML = (data.items || []).map(item => `
      <tr>
        <td>${esc(item.row_number)}</td>
        <td><strong class="table-strong">${esc(item.full_name || '—')}</strong></td>
        <td>${esc(item.phone || '—')}</td>
        <td>${esc(item.email || '—')}</td>
        <td>${esc(item.stage_code || 'NEW')}</td>
        <td><span class="lead-import-row-status ${item.valid ? 'valid' : 'invalid'}">${esc(item.message || (item.valid ? 'Ready to import' : 'Invalid row'))}</span></td>
      </tr>`).join('') || '<tr><td colspan="6" class="empty-row">No lead rows found.</td></tr>';
    const summary = isComplete
      ? `${Number(data.imported_rows || 0)} lead${Number(data.imported_rows || 0) === 1 ? '' : 's'} imported. ${Number(data.invalid_rows || 0)} row${Number(data.invalid_rows || 0) === 1 ? '' : 's'} need correction.`
      : `${Number(data.valid_rows || 0)} valid row${Number(data.valid_rows || 0) === 1 ? '' : 's'} ready to import.`;
    document.getElementById('leadCommitSummary').textContent = summary;
    const canImport = !isComplete && Number(data.valid_rows || 0) > 0;
    document.getElementById('commitLeadImportButton').disabled = !canImport;
    document.getElementById('commitLeadImportButtonSticky').disabled = !canImport;
    document.getElementById('commitLeadImportButton').textContent = isComplete ? 'Import complete' : 'Import valid leads';
    document.getElementById('commitLeadImportButtonSticky').textContent = isComplete ? 'Import complete' : 'Import valid leads';
    document.getElementById('leadPreviewSection').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  async function postWorkbook(path) {
    const file = fileInput.files?.[0];
    if (!file) throw new Error('Choose an Excel workbook first.');
    if (!file.name.toLowerCase().endsWith('.xlsx')) throw new Error('Upload an Excel .xlsx workbook. ZIP files are not supported for leads.');
    if (file.size > 10 * 1024 * 1024) throw new Error('Excel workbook exceeds the 10 MB upload limit.');

    const data = new FormData();
    data.append('import_name', document.getElementById('leadImportName').value.trim());
    data.append('file', file);
    const response = await fetch(`${base}/${path}`, { method: 'POST', body: data });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || 'Unable to process this lead workbook.');
    return result;
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    showMessage('');
    const button = document.getElementById('previewLeadImportButton');
    button.disabled = true;
    button.textContent = 'Validating…';
    try {
      const result = await postWorkbook('preview');
      render(result);
      showMessage('Validation complete. Review the rows before importing.', 'success');
    } catch (error) {
      showMessage(error.message || 'Unable to validate this workbook.', 'error');
    } finally {
      button.disabled = false;
      button.textContent = 'Upload & validate';
    }
  });

  async function commitImport() {
    if (!hasPreview || completed) return;
    const validCount = Number(document.getElementById('leadPreviewValid').textContent || 0);
    if (!validCount || !confirm(`Import ${validCount} valid lead${validCount === 1 ? '' : 's'} into this workspace?`)) return;
    showMessage('');
    setBusy(true);
    document.getElementById('commitLeadImportButton').textContent = 'Importing…';
    document.getElementById('commitLeadImportButtonSticky').textContent = 'Importing…';
    try {
      const result = await postWorkbook('commit');
      render(result, true);
      showMessage('Lead import complete. Open Leads to review the imported records.', 'success');
    } catch (error) {
      showMessage(error.message || 'Unable to import the workbook.', 'error');
      setBusy(false);
    }
  }

  document.getElementById('commitLeadImportButton').addEventListener('click', commitImport);
  document.getElementById('commitLeadImportButtonSticky').addEventListener('click', commitImport);
  fileInput.addEventListener('change', () => {
    hasPreview = false;
    completed = false;
    previewSection.hidden = true;
    document.getElementById('leadSelectedFileName').textContent = fileInput.files?.[0]?.name || 'No file selected';
    showMessage('');
  });
  document.getElementById('downloadLeadTemplateButton').addEventListener('click', () => {
    window.location.href = `${base}/template`;
  });
})();
