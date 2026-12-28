(() => {
  'use strict';
  const slug = document.body.dataset.tenantSlug;
  const api = (p, o = {}) => fetch(`/t/${encodeURIComponent(slug)}${p}`, { headers: { 'Content-Type': 'application/json' }, ...o });
  const esc = v => String(v ?? '').replace(/[&<>"]/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[m]));
  const showMsg = (text, kind = 'success') => {
    const el = document.getElementById('settingsStatusMsg');
    if (el) el.innerHTML = text ? `<div class="inline-message ${kind}" style="margin:0">${esc(text)}</div>` : '';
  };

  async function loadSettings() {
    try {
      const r = await api('/api/settings');
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Unable to load workspace settings.');
      const p = d.profile || {};
      const pref = d.preferences || {};
      document.getElementById('setBusinessName').value = p.business_name || '';
      document.getElementById('setSlug').value = p.slug || slug;
      document.getElementById('setCompanyEmail').value = p.company_email || '';
      document.getElementById('setCompanyPhone').value = p.company_phone || '';
      document.getElementById('setCountry').value = p.country || 'UAE';
      document.getElementById('setCity').value = p.city || 'Dubai';
      document.getElementById('setTimezone').value = p.timezone || 'Asia/Dubai';
      if (p.logo_url && document.getElementById('companyLogoPreview')) {
        document.getElementById('companyLogoPreview').src = p.logo_url;
      }
      document.getElementById('setAccentColor').value = pref.brand_accent_color || '#0176d3';
      document.getElementById('setCallStart').value = pref.calling_window_start || '09:00';
      document.getElementById('setCallEnd').value = pref.calling_window_end || '18:00';
      document.getElementById('setDefaultLang').value = pref.default_language || 'en';
      document.getElementById('setNotifEmail').value = pref.notification_email || '';
      document.getElementById('setBilingual').checked = pref.bilingual_arabic_enabled !== false;
      document.getElementById('setDncr').checked = pref.dncr_check_required !== false;
      document.getElementById('setAutoLead').checked = pref.auto_create_lead_from_brain !== false;
      document.getElementById('setNotifyViewing').checked = pref.notify_on_viewing_request !== false;
    } catch (e) {
      showMsg(e.message, 'error');
    }
  }

  document.getElementById('workspaceSettingsForm').addEventListener('submit', async e => {
    e.preventDefault();
    showMsg('');
    const payload = {
      profile: {
        business_name: document.getElementById('setBusinessName').value.trim(),
        company_email: document.getElementById('setCompanyEmail').value.trim(),
        company_phone: document.getElementById('setCompanyPhone').value.trim(),
        country: document.getElementById('setCountry').value.trim(),
        city: document.getElementById('setCity').value.trim(),
        timezone: document.getElementById('setTimezone').value.trim(),
      },
      preferences: {
        brand_accent_color: document.getElementById('setAccentColor').value,
        calling_window_start: document.getElementById('setCallStart').value,
        calling_window_end: document.getElementById('setCallEnd').value,
        default_language: document.getElementById('setDefaultLang').value,
        notification_email: document.getElementById('setNotifEmail').value.trim(),
        bilingual_arabic_enabled: document.getElementById('setBilingual').checked,
        dncr_check_required: document.getElementById('setDncr').checked,
        auto_create_lead_from_brain: document.getElementById('setAutoLead').checked,
        notify_on_viewing_request: document.getElementById('setNotifyViewing').checked,
      },
    };
    const r = await api('/api/settings', { method: 'PUT', body: JSON.stringify(payload) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { showMsg(d.detail || 'Unable to save settings.', 'error'); return; }
    showMsg('Workspace settings saved.', 'success');
  });

  const logoInput = document.getElementById('companyLogoInput');
  if (logoInput) {
    logoInput.addEventListener('change', async () => {
      const f = logoInput.files && logoInput.files[0];
      if (!f) return;
      const fd = new FormData();
      fd.append('file', f);
      showMsg('Uploading company logo...', 'info');
      const r = await fetch(`/t/${encodeURIComponent(slug)}/api/settings/logo`, { method: 'POST', body: fd });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) { showMsg(d.detail || 'Logo upload failed.', 'error'); return; }
      if (d.logo_url) document.getElementById('companyLogoPreview').src = `${d.logo_url}?t=${Date.now()}`;
      showMsg('Company logo updated!', 'success');
    });
  }

  loadSettings();
})();
