(() => {
  'use strict';
  const root = document.getElementById('tenantAccount');
  if (!root) return;
  const toggle = document.getElementById('tenantAccountTrigger');
  const menu = document.getElementById('tenantAccountMenu');
  const status = document.getElementById('tenantProfileStatus');
  const themeKey = 'agentos-tenant-theme';
  const validThemes = ['light', 'dark'];
  const stored = () => { try { return localStorage.getItem(themeKey) || 'light'; } catch { return 'light'; } };
  const themeButtons = [...menu.querySelectorAll('[data-tenant-theme]')];
  function applyTheme(choice) {
    const normalized = validThemes.includes(choice) ? choice : 'light';
    document.documentElement.dataset.agentosTheme = normalized;
    themeButtons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.tenantTheme === normalized)));
  }
  applyTheme(stored());
  themeButtons.forEach(button => button.addEventListener('click', () => {
    const choice = button.dataset.tenantTheme;
    try { localStorage.setItem(themeKey, choice); } catch { /* Storage unavailable; temporary preference still works */ }
    applyTheme(choice);
  }));
  const setOpen = open => { menu.hidden = !open; toggle.setAttribute('aria-expanded', String(open)); };
  toggle.addEventListener('click', () => setOpen(menu.hidden));
  document.addEventListener('click', event => { if (!root.contains(event.target)) setOpen(false); });
  document.addEventListener('keydown', event => { if (event.key === 'Escape' && !menu.hidden) { setOpen(false); toggle.focus(); } });
  document.getElementById('tenantProfileLogout')?.addEventListener('click', async () => {
    const slug = document.body.dataset.tenantSlug;
    if (!slug) return;
    status.textContent = '';
    try {
      const response = await fetch(`/t/${encodeURIComponent(slug)}/api/auth/logout`, {method:'POST',credentials:'same-origin'});
      if (!response.ok) throw new Error('Unable to sign out. Please try again.');
      const data = await response.json();
      location.href = data.redirect || `/t/${encodeURIComponent(slug)}/login`;
    } catch (error) { status.textContent = error.message || 'Sign out failed.'; }
  });

  // In-app notifications bell
  const notifBtn = document.getElementById('tenantNotifBtn');
  const notifMenu = document.getElementById('tenantNotifMenu');
  const notifBadge = document.getElementById('tenantNotifBadge');
  const notifList = document.getElementById('tenantNotifList');
  const notifLabel = document.getElementById('tenantNotifCountLabel');
  const slug = document.body.dataset.tenantSlug;
  if (notifBtn && notifMenu && slug) {
    const escN = v => String(v ?? '').replace(/[&<>"]/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[m]));
    async function loadNotifs() {
      try {
        const res = await fetch(`/t/${encodeURIComponent(slug)}/api/notifications`, { credentials: 'same-origin' });
        if (!res.ok) return;
        const d = await res.json();
        const items = d.items || [];
        const cnt = Number(d.unread_count || items.length || 0);
        if (notifBadge) {
          notifBadge.textContent = cnt > 99 ? '99+' : String(cnt);
          notifBadge.hidden = cnt === 0;
        }
        if (notifLabel) notifLabel.textContent = cnt ? `${cnt} active` : 'All caught up';
        if (notifList) {
          notifList.innerHTML = items.length ? items.map(it => `
            <a href="${escN(it.href)}" style="display:block;padding:8px 10px;border:1px solid #edf1f5;border-radius:10px;text-decoration:none;background:#fbfdff">
              <strong style="display:block;font-size:11px;color:#0b1f3a">${escN(it.title)}</strong>
              <span style="display:block;font-size:10px;color:#687b91;margin-top:2px">${escN(it.detail)}</span>
            </a>`).join('') : '<div style="padding:12px;text-align:center;color:#8a9aae">No pending alerts right now.</div>';
        }
      } catch { /* ignore */ }
    }
    loadNotifs();
    notifBtn.addEventListener('click', e => {
      e.stopPropagation();
      const open = notifMenu.hidden;
      notifMenu.hidden = !open;
      notifBtn.setAttribute('aria-expanded', String(open));
      if (open) loadNotifs();
    });
    document.addEventListener('click', e => {
      if (!notifBtn.contains(e.target) && !notifMenu.contains(e.target)) {
        notifMenu.hidden = true;
        notifBtn.setAttribute('aria-expanded', 'false');
      }
    });
  }
})();
