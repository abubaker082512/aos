(() => {
  const sidebar = document.querySelector('.sidebar');
  const toggle = document.querySelector('[data-mobile-sidebar-toggle]');
  if (!sidebar || !toggle) return;

  if (!sidebar.id) sidebar.id = 'appSidebar';
  toggle.setAttribute('aria-controls', sidebar.id);
  toggle.setAttribute('aria-expanded', 'false');

  const breakpoint = Number(sidebar.dataset.mobileBreakpoint || 800);
  const mobile = window.matchMedia(`(max-width: ${breakpoint}px)`);
  const mainContent = document.querySelector('.main-shell, .main-area');
  const backdrop = document.createElement('button');
  backdrop.type = 'button';
  backdrop.className = 'mobile-sidebar-backdrop';
  backdrop.setAttribute('aria-label', 'Close navigation menu');
  backdrop.hidden = true;
  sidebar.insertAdjacentElement('afterend', backdrop);

  function closeMenu() {
    document.body.classList.remove('mobile-sidebar-open');
    toggle.setAttribute('aria-expanded', 'false');
    toggle.setAttribute('aria-label', 'Open navigation menu');
    backdrop.hidden = true;
    sidebar.inert = mobile.matches;
    if (mainContent) mainContent.inert = false;
  }

  function openMenu() {
    if (!mobile.matches) return;
    document.body.classList.add('mobile-sidebar-open');
    toggle.setAttribute('aria-expanded', 'true');
    toggle.setAttribute('aria-label', 'Close navigation menu');
    backdrop.hidden = false;
    sidebar.inert = false;
    if (mainContent) mainContent.inert = true;
    (sidebar.querySelector('.nav-item.active') || sidebar.querySelector('.nav-item'))?.focus();
  }

  function syncViewport() {
    if (!mobile.matches) {
      document.body.classList.remove('mobile-sidebar-open');
      toggle.setAttribute('aria-expanded', 'false');
      backdrop.hidden = true;
      sidebar.inert = false;
      if (mainContent) mainContent.inert = false;
    } else {
      closeMenu();
    }
  }

  toggle.addEventListener('click', () => {
    if (document.body.classList.contains('mobile-sidebar-open')) closeMenu();
    else openMenu();
  });
  backdrop.addEventListener('click', closeMenu);
  sidebar.addEventListener('click', (event) => {
    if (event.target.closest('.nav-item')) closeMenu();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && document.body.classList.contains('mobile-sidebar-open')) {
      closeMenu();
      toggle.focus();
    }
  });
  if (mobile.addEventListener) mobile.addEventListener('change', syncViewport);
  else mobile.addListener(syncViewport);
  syncViewport();
})();
