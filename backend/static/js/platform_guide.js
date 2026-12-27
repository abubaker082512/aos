(() => {
  const $ = selector => document.querySelector(selector);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);
  const api = async (path, options = {}) => {
    const response = await fetch(path, {
      ...options,
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) }
    });
    const data = await response.json().catch(() => ({}));
    if (response.status === 401) {
      location = '/platform/login';
      throw new Error('Your platform session has expired.');
    }
    if (!response.ok) throw new Error(data.detail || 'Guide request failed.');
    return data;
  };
  const message = (text, type = 'success') => {
    const node = $('#platformGuideMessage');
    node.textContent = text;
    node.className = `guide-message ${type}`;
  };
  const dateText = value => value ? new Date(value).toLocaleString() : '—';

  async function loadGuides() {
    const data = await api('/api/platform/guides');
    const active = data.active || {};
    const list = data.items || [];
    const sourceLabels = {
      BUNDLED: 'Bundled guide active',
      FILE_OVERRIDE: 'Filesystem override active',
      FILE_OVERRIDE_MISSING: 'Configured guide file is missing'
    };
    $('#guideActiveBadge').textContent = sourceLabels[active.source]
      || `Version ${Number(active.version)} published`;
    $('#platformGuideActiveMeta').textContent = active.source === 'BUNDLED'
      ? 'Using the bundled guide. Publish a version to create managed history.'
      : active.source === 'FILE_OVERRIDE'
        ? 'AGENTOS_SHARED_GUIDE_PATH is set, so this file takes precedence over published versions.'
        : active.source === 'FILE_OVERRIDE_MISSING'
          ? 'AGENTOS_SHARED_GUIDE_PATH points to a file that is not available.'
          : `Version ${Number(active.version)} · Published ${dateText(active.published_at)}`;
    $('#platformGuideActiveContent').textContent = active.content || 'No active guide content.';
    $('#platformGuideVersions').innerHTML = list.length ? list.map(item => `
      <article class="guide-version ${item.status === 'PUBLISHED' ? 'is-published' : ''}">
        <div class="guide-version-info">
          <strong>Version ${Number(item.version)} · ${esc(item.file_name)}</strong>
          <span>${esc(item.status)} · Created ${esc(dateText(item.created_at))}${item.created_by_name ? ` · by ${esc(item.created_by_name)}` : ''}</span>
        </div>
        <div class="guide-version-actions">
          <button class="btn secondary" type="button" data-guide-preview="${esc(item.id)}">Preview</button>
          ${item.status === 'PUBLISHED' ? '<span class="guide-status">Published</span>' : `<button class="btn primary" type="button" data-guide-publish="${esc(item.id)}">Publish</button>`}
        </div>
      </article>`).join('') : '<p class="empty-mini">No managed versions yet. The bundled guide is active.</p>';
  }

  window.loadPlatformGuides = () => loadGuides().catch(error => {
    $('#guideActiveBadge').textContent = 'Guide status unavailable';
    message(error.message, 'error');
  });

  $('#platformGuideFile').addEventListener('change', async event => {
    const file = event.target.files?.[0];
    if (!file) return;
    const extension = file.name.split('.').pop()?.toLowerCase();
    if (!['md', 'txt'].includes(extension)) {
      message('Choose a Markdown (.md) or text (.txt) guide file.', 'error');
      event.target.value = '';
      return;
    }
    if (file.size > 88_000) {
      message('The selected file is too large. Guide content is limited to 22,000 characters.', 'error');
      event.target.value = '';
      return;
    }
    $('#platformGuideFileName').value = file.name;
    $('#platformGuideContent').value = await file.text();
    message(`Loaded ${file.name}. Save it as a draft to review before publishing.`, 'working');
  });

  $('#platformGuideForm').addEventListener('submit', async event => {
    event.preventDefault();
    const button = $('#saveGuideDraft');
    const content = $('#platformGuideContent').value;
    if (!content.trim()) return message('Add guide instructions before saving.', 'error');
    button.disabled = true;
    try {
      const result = await api('/api/platform/guides', {
        method: 'POST',
        body: JSON.stringify({
          file_name: $('#platformGuideFileName').value,
          content
        })
      });
      message(`Version ${Number(result.guide.version)} saved as a draft. Review it in the version list before publishing.`);
      $('#platformGuideFile').value = '';
      await loadGuides();
    } catch (error) {
      message(error.message, 'error');
    } finally {
      button.disabled = false;
    }
  });

  $('#platformGuideVersions').addEventListener('click', async event => {
    const preview = event.target.closest('[data-guide-preview]');
    const publish = event.target.closest('[data-guide-publish]');
    if (!preview && !publish) return;
    try {
      if (preview) {
        const guide = await api(`/api/platform/guides/${encodeURIComponent(preview.dataset.guidePreview)}`);
        $('#platformGuideFileName').value = guide.file_name;
        $('#platformGuideContent').value = guide.content;
        message(`Loaded version ${Number(guide.version)} into the editor. Saving creates a separate draft.`, 'working');
        $('#platformGuideForm').scrollIntoView({ behavior: 'smooth', block: 'start' });
        return;
      }
      if (!window.confirm('Publish this guide for all AgentOS tenants? New Brain requests will use it immediately.')) return;
      publish.disabled = true;
      const result = await api(`/api/platform/guides/${encodeURIComponent(publish.dataset.guidePublish)}/publish`, { method: 'POST' });
      message(`Version ${Number(result.guide.version)} is now active for all tenants.`);
      await loadGuides();
    } catch (error) {
      message(error.message, 'error');
      if (publish) publish.disabled = false;
    }
  });

  $('#copyActiveGuide').addEventListener('click', () => {
    const content = $('#platformGuideActiveContent').textContent;
    if (!content || content === 'No active guide content.') return;
    $('#platformGuideFileName').value = 'UNIFIED_AGENT_GUIDE.md';
    $('#platformGuideContent').value = content;
    message('Active instructions copied into the editor. Save to create a draft.', 'working');
    $('#platformGuideForm').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  $('#refreshPlatformGuides').addEventListener('click', async () => {
    try {
      await loadGuides();
      message('Guide versions refreshed.', 'working');
    } catch (error) {
      message(error.message, 'error');
    }
  });

  $('#guideLogout').addEventListener('click', async () => {
    try {
      await api('/api/platform/logout', { method: 'POST' });
    } finally {
      location = '/platform/login';
    }
  });

  window.loadPlatformGuides();
})();
