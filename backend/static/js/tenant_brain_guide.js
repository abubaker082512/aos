(() => {
  const slug = document.body.dataset.tenantSlug;
  const api = (path, options = {}) => fetch(`/t/${encodeURIComponent(slug)}${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) }
  });
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);
  const message = (text, type = 'success') => {
    const node = document.querySelector('#brainGuideMessage');
    node.textContent = text;
    node.className = `brain-guide-message ${type}`;
  };

  async function loadGuideVersions() {
    const list = document.querySelector('#brainGuideVersions');
    const current = document.querySelector('#brainGuidePublished');
    const status = document.querySelector('#brainGuidePublishedStatus');
    try {
      const response = await api('/api/brain/guides');
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || 'Unable to load guide versions.');
      const items = data.items || [];
      const published = items.find(item => item.status === 'PUBLISHED');
      if (!items.length) {
        list.innerHTML = '<p class="brain-guide-empty">No guide versions yet. Upload your first guide draft to get started.</p>';
      } else {
        list.innerHTML = items.map(item => `
          <article class="brain-guide-version ${item.status === 'PUBLISHED' ? 'is-published' : ''}">
            <div class="brain-guide-version-info">
              <strong>Version ${Number(item.version)} <span>·</span> ${esc(item.file_name)}</strong>
              <span>${esc(item.status)} · ${esc(item.created_at || '')}${item.uploaded_by_name ? ` · by ${esc(item.uploaded_by_name)}` : ''}</span>
            </div>
            <div class="brain-guide-version-actions">
              ${item.status === 'PUBLISHED' ? '<span class="brain-guide-status-pill">Published</span>' : '<span class="brain-guide-draft-pill">Draft</span>'}
              <button class="btn btn-secondary compact" type="button" data-guide-preview="${esc(item.id)}">Preview</button>
              ${item.status === 'PUBLISHED' ? '' : `<button class="btn btn-primary compact" type="button" data-guide-publish="${esc(item.id)}">Publish this version</button>`}
            </div>
          </article>`).join('');
      }
      status.textContent = published ? `Version ${Number(published.version)} active` : 'Not published';
      if (published) {
        current.innerHTML = `<strong>${esc(published.file_name)}</strong><span>Version ${Number(published.version)} · Published ${esc(published.published_at || published.created_at || '')}</span>`;
        const response = await api(`/api/brain/guides/${encodeURIComponent(published.id)}`);
        const guide = await response.json().catch(() => ({}));
        if (response.ok) document.querySelector('#brainGuidePreview').textContent = guide.content || '';
      } else {
        current.innerHTML = '<p class="brain-guide-empty">No instructions are active yet. Upload and publish a guide to configure the Brain.</p>';
        document.querySelector('#brainGuidePreview').textContent = 'No published guide yet.';
      }
    } catch (error) {
      list.innerHTML = `<p class="brain-guide-empty error">${esc(error.message || 'Unable to load guide versions.')}</p>`;
    }
  }

  document.querySelector('#brainGuideForm').addEventListener('submit', async event => {
    event.preventDefault();
    const fileInput = document.querySelector('#brainGuideFile');
    const file = fileInput.files?.[0];
    if (!file) return message('Choose a .md or .txt guide file.', 'error');
    const button = event.currentTarget.querySelector('button[type="submit"]');
    button.disabled = true;
    message('Uploading your guide draft…', 'working');
    try {
      const form = new FormData();
      form.append('file', file);
      const response = await fetch(`/t/${encodeURIComponent(slug)}/api/brain/guides/upload`, { method: 'POST', body: form });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || 'Unable to upload guide.');
      fileInput.value = '';
      message(`Draft version ${data.guide.version} uploaded. Review it below before publishing.`);
      await loadGuideVersions();
    } catch (error) {
      message(error.message || 'Unable to upload guide.', 'error');
    } finally {
      button.disabled = false;
    }
  });

  document.querySelector('#brainGuideVersions').addEventListener('click', async event => {
    const preview = event.target.closest('[data-guide-preview]');
    const publish = event.target.closest('[data-guide-publish]');
    try {
      if (preview) {
        const response = await api(`/api/brain/guides/${encodeURIComponent(preview.dataset.guidePreview)}`);
        const guide = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(guide.detail || 'Unable to preview guide.');
        document.querySelector('#brainGuidePreview').textContent = guide.content || '';
        document.querySelector('#brainGuidePreview').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        message(`Previewing version ${guide.version}.`);
        return;
      }
      if (!publish) return;
      publish.disabled = true;
      message('Publishing guide…', 'working');
      const response = await api(`/api/brain/guides/${encodeURIComponent(publish.dataset.guidePublish)}/publish`, { method: 'POST' });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || 'Unable to publish guide.');
      message(`Version ${data.guide.version} is published. New Brain replies will follow its instructions.`);
      await loadGuideVersions();
    } catch (error) {
      message(error.message || 'Unable to complete guide action.', 'error');
      if (publish) publish.disabled = false;
    }
  });

  document.querySelector('#refreshBrainGuides').addEventListener('click', loadGuideVersions);
  loadGuideVersions();
})();
