(() => {
  'use strict';
  const slug = document.body.dataset.tenantSlug;
  const api = (p, o = {}) => fetch(`/t/${encodeURIComponent(slug)}${p}`, { headers: { 'Content-Type': 'application/json' }, ...o });
  const esc = v => String(v ?? '').replace(/[&<>"]/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[m]));
  const showMsg = (id, text, kind = 'success') => {
    const el = document.getElementById(id);
    if (el) el.innerHTML = text ? `<div class="inline-message ${kind}" style="margin:0">${esc(text)}</div>` : '';
  };

  function setBadge(id, status) {
    const el = document.getElementById(id);
    if (!el) return;
    const s = String(status || 'NOT_CONFIGURED').toUpperCase();
    el.className = 'channel-badge ' + (s === 'CONNECTED' ? 'connected' : s === 'CONFIGURED' ? 'configured' : s === 'ERROR' ? 'error' : '');
    el.textContent = s.replaceAll('_', ' ');
  }

  function paintChannels(channels) {
    const v = channels.VOICE || {};
    const vc = v.config || {};
    setBadge('voiceStatusBadge', v.status);
    document.getElementById('voiceProvider').value = v.provider || 'BYOC_SIP';
    document.getElementById('voicePhone').value = v.phone_number || '';
    document.getElementById('voiceLang').value = vc.language || 'en-AE';
    document.getElementById('voiceAccountSid').value = vc.account_sid || vc.sip_domain || '';
    document.getElementById('voiceWinStart').value = vc.calling_window_start || '09:00';
    document.getElementById('voiceWinEnd').value = vc.calling_window_end || '18:00';
    document.getElementById('voiceDisclosure').value = vc.ai_disclosure || '';
    document.getElementById('voiceInboundUrl').textContent = (v.webhooks || {}).inbound_voice || '—';
    document.getElementById('voiceStatusUrl').textContent = (v.webhooks || {}).status_callback || '—';

    const w = channels.WHATSAPP || {};
    const wc = w.config || {};
    setBadge('waStatusBadge', w.status);
    document.getElementById('waProvider').value = w.provider || 'META_CLOUD_API';
    document.getElementById('waPhone').value = w.phone_number || '';
    document.getElementById('waWabaId').value = wc.waba_id || '';
    document.getElementById('waPhoneNumberId').value = wc.phone_number_id || '';
    document.getElementById('waVerifyToken').value = wc.verify_token || '';
    document.getElementById('waAutoReply').checked = wc.auto_reply_enabled !== false;
    document.getElementById('waInboundUrl').textContent = (w.webhooks || {}).inbound_whatsapp || '—';

    const wg = channels.WIDGET || {};
    const wgc = wg.config || {};
    setBadge('widgetStatusBadge', wg.status || 'CONNECTED');
    document.getElementById('widgetTitle').value = wg.display_name || '';
    document.getElementById('widgetColor').value = wgc.accent_color || '#0176d3';
    document.getElementById('widgetWelcome').value = wgc.welcome_message || '';
    document.getElementById('widgetDomains').value = wgc.allowed_domains || '*';
    document.getElementById('widgetEmbedCode').value = wg.embed_snippet || '';
  }

  async function loadChannels() {
    try {
      const r = await api('/api/channels');
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Unable to load channels.');
      paintChannels(d.channels || {});
    } catch (e) {
      showMsg('voiceChannelMsg', e.message, 'error');
    }
  }

  document.getElementById('voiceChannelForm').addEventListener('submit', async e => {
    e.preventDefault();
    showMsg('voiceChannelMsg', '');
    const secret = document.getElementById('voiceSecret').value.trim();
    const payload = {
      provider: document.getElementById('voiceProvider').value,
      phone_number: document.getElementById('voicePhone').value.trim(),
      config: {
        language: document.getElementById('voiceLang').value,
        account_sid: document.getElementById('voiceAccountSid').value.trim(),
        calling_window_start: document.getElementById('voiceWinStart').value,
        calling_window_end: document.getElementById('voiceWinEnd').value,
        ai_disclosure: document.getElementById('voiceDisclosure').value.trim(),
      },
      credentials: secret ? { auth_token: secret } : undefined,
    };
    const r = await api('/api/channels/VOICE', { method: 'PUT', body: JSON.stringify(payload) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { showMsg('voiceChannelMsg', d.detail || 'Save failed.', 'error'); return; }
    document.getElementById('voiceSecret').value = '';
    showMsg('voiceChannelMsg', 'Voice BYON channel saved securely.', 'success');
    await loadChannels();
  });

  document.getElementById('waChannelForm').addEventListener('submit', async e => {
    e.preventDefault();
    showMsg('waChannelMsg', '');
    const token = document.getElementById('waAccessToken').value.trim();
    const payload = {
      provider: document.getElementById('waProvider').value,
      phone_number: document.getElementById('waPhone').value.trim(),
      config: {
        waba_id: document.getElementById('waWabaId').value.trim(),
        phone_number_id: document.getElementById('waPhoneNumberId').value.trim(),
        verify_token: document.getElementById('waVerifyToken').value.trim(),
        auto_reply_enabled: document.getElementById('waAutoReply').checked,
      },
      credentials: token ? { access_token: token } : undefined,
    };
    const r = await api('/api/channels/WHATSAPP', { method: 'PUT', body: JSON.stringify(payload) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { showMsg('waChannelMsg', d.detail || 'Save failed.', 'error'); return; }
    document.getElementById('waAccessToken').value = '';
    showMsg('waChannelMsg', 'WhatsApp Business channel saved securely.', 'success');
    await loadChannels();
  });

  document.getElementById('widgetChannelForm').addEventListener('submit', async e => {
    e.preventDefault();
    showMsg('widgetChannelMsg', '');
    const payload = {
      display_name: document.getElementById('widgetTitle').value.trim(),
      config: {
        enabled: true,
        accent_color: document.getElementById('widgetColor').value,
        welcome_message: document.getElementById('widgetWelcome').value.trim(),
        allowed_domains: document.getElementById('widgetDomains').value.trim() || '*',
      },
    };
    const r = await api('/api/channels/WIDGET', { method: 'PUT', body: JSON.stringify(payload) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { showMsg('widgetChannelMsg', d.detail || 'Save failed.', 'error'); return; }
    showMsg('widgetChannelMsg', 'Widget settings saved and embed snippet updated.', 'success');
    await loadChannels();
  });

  async function runTest(type, msgId) {
    showMsg(msgId, 'Testing channel…', 'info');
    const r = await api(`/api/channels/${type}/test`, { method: 'POST' });
    const d = await r.json().catch(() => ({}));
    showMsg(msgId, d.message || d.detail || 'Test completed.', d.ok ? 'success' : 'error');
    await loadChannels();
  }
  document.getElementById('testVoiceBtn').addEventListener('click', () => runTest('VOICE', 'voiceChannelMsg'));
  document.getElementById('testWaBtn').addEventListener('click', () => runTest('WHATSAPP', 'waChannelMsg'));
  document.getElementById('refreshChannelsBtn').addEventListener('click', loadChannels);

  document.querySelectorAll('[data-copy-target]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const target = document.getElementById(btn.dataset.copyTarget);
      const val = target?.value ?? target?.textContent ?? '';
      if (!val || val === '—') return;
      try {
        await navigator.clipboard.writeText(val);
        const orig = btn.textContent;
        btn.textContent = 'Copied!';
        setTimeout(() => { btn.textContent = orig; }, 1500);
      } catch { /* ignore */ }
    });
  });

  loadChannels();
})();
