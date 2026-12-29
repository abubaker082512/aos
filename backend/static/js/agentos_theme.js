/* AgentOS by Nextio — Titanium Light & Deep Night Dark Interactive Runtime */
(() => {
  'use strict';

  const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const root = document.documentElement;
  const themeBtn = document.getElementById('theme-switch');
  const metaTheme = document.querySelector('meta[name="theme-color"]');
  const metaScheme = document.querySelector('meta[name="color-scheme"]');

  // 1. Light / Dark Mode Switch (persisted in localStorage, Dark Reader aware)
  function isDarkReaderActive() {
    return (
      root.hasAttribute('data-darkreader-mode') ||
      Boolean(document.querySelector('style.darkreader, meta[name="darkreader-lock"]'))
    );
  }
  function isNight() {
    const t = root.getAttribute('data-agentos-theme');
    return t === 'dark' || root.getAttribute('data-agentos-reader') === 'dark';
  }
  function syncThemeUi() {
    const night = isNight();
    const dr = isDarkReaderActive();
    if (themeBtn) {
      themeBtn.setAttribute('aria-pressed', String(night));
      themeBtn.disabled = dr;
      const lbl = dr
        ? 'Dark Reader is active'
        : night
          ? 'Switch to light mode'
          : 'Switch to dark mode';
      themeBtn.setAttribute('aria-label', lbl);
      themeBtn.title = lbl;
    }
    if (metaTheme) metaTheme.content = night ? '#07111e' : '#dce9f3';
    if (metaScheme) metaScheme.content = night ? 'dark' : 'light';
    window.dispatchEvent(new Event('agentos-theme-change'));
  }
  themeBtn?.addEventListener('click', () => {
    const next = isNight() ? 'light' : 'dark';
    root.setAttribute('data-agentos-theme', next);
    try { localStorage.setItem('agentos-theme', next); } catch (_) {}
    syncThemeUi();
  });
  syncThemeUi();

  // 2. Scroll Progress Line
  const progressBar = document.getElementById('dkProgressBar');
  if (progressBar) {
    window.addEventListener('scroll', () => {
      const h = document.documentElement.scrollHeight - window.innerHeight;
      const p = h > 0 ? Math.min(1, Math.max(0, window.scrollY / h)) : 0;
      progressBar.style.transform = `scaleX(${p})`;
    }, { passive: true });
  }

  // 3. Mobile Hamburger Drawer
  const menuBtn = document.getElementById('menuToggleBtn');
  const navDrawer = document.getElementById('navLinks');
  if (menuBtn && navDrawer) {
    menuBtn.addEventListener('click', () => {
      const open = navDrawer.classList.toggle('open');
      menuBtn.setAttribute('aria-expanded', String(open));
      menuBtn.textContent = open ? '✕' : '☰';
    });
    navDrawer.querySelectorAll('a').forEach((a) => {
      a.addEventListener('click', () => {
        navDrawer.classList.remove('open');
        menuBtn.setAttribute('aria-expanded', 'false');
        menuBtn.textContent = '☰';
      });
    });
  }

  // 4. Cursor-Reactive Constellation Network Canvas (Theme-Aware!)
  const canvas = document.getElementById('network');
  const hero = document.querySelector('.hero');
  if (canvas && hero && canvas.getContext) {
    const ctx = canvas.getContext('2d');
    let W = 0, H = 0, points = [], pointer = { x: -9999, y: -9999 };
    const resize = () => {
      W = hero.clientWidth;
      H = hero.clientHeight;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(W * dpr);
      canvas.height = Math.round(H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const count = Math.min(96, Math.max(36, Math.floor((W * H) / 12000)));
      points = Array.from({ length: count }, () => ({
        x: Math.random() * W,
        y: Math.random() * H,
        vx: (Math.random() - 0.5) * 0.28,
        vy: (Math.random() - 0.5) * 0.28,
      }));
    };
    const track = (x, y) => {
      const r = hero.getBoundingClientRect();
      pointer.x = x - r.left;
      pointer.y = y - r.top;
      if (!reduce && W && H) {
        hero.style.setProperty('--par-x', (((pointer.x / W) - 0.5) * 14).toFixed(2) + 'px');
        hero.style.setProperty('--par-y', (((pointer.y / H) - 0.5) * 11).toFixed(2) + 'px');
      }
    };
    hero.addEventListener('pointermove', (e) => track(e.clientX, e.clientY), { passive: true });
    hero.addEventListener('pointerleave', () => {
      pointer.x = -9999; pointer.y = -9999;
      hero.style.setProperty('--par-x', '0px');
      hero.style.setProperty('--par-y', '0px');
    });
    const frame = () => {
      const night = isNight();
      ctx.clearRect(0, 0, W, H);
      if (pointer.x >= 0 && pointer.y >= 0) {
        const g = ctx.createRadialGradient(pointer.x, pointer.y, 0, pointer.x, pointer.y, 130);
        g.addColorStop(0, night ? 'rgba(20,135,235,.22)' : 'rgba(50,182,231,.18)');
        g.addColorStop(1, 'rgba(50,182,231,0)');
        ctx.fillStyle = g;
        ctx.fillRect(0, 0, W, H);
      }
      for (let i = 0; i < points.length; i++) {
        const a = points[i];
        if (!reduce) {
          a.x += a.vx; a.y += a.vy;
          if (a.x < 0 || a.x > W) a.vx *= -1;
          if (a.y < 0 || a.y > H) a.vy *= -1;
        }
        for (let j = i + 1; j < points.length; j++) {
          const b = points[j];
          const d = Math.hypot(a.x - b.x, a.y - b.y);
          if (d < 138) {
            ctx.strokeStyle = (night ? 'rgba(40,147,237,' : 'rgba(17,126,182,') + ((night ? 0.44 : 0.34) * (1 - d / 138)).toFixed(3) + ')';
            ctx.lineWidth = 0.8;
            ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
          }
        }
        const pd = Math.hypot(a.x - pointer.x, a.y - pointer.y);
        if (pd < 155) {
          ctx.strokeStyle = (night ? 'rgba(80,202,255,' : 'rgba(0,130,185,') + (0.68 * (1 - pd / 155)).toFixed(3) + ')';
          ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(pointer.x, pointer.y); ctx.stroke();
        }
        ctx.fillStyle = pd < 155 ? (night ? '#9df4ff' : '#00a3cd') : (night ? 'rgba(84,182,246,.65)' : 'rgba(18,116,174,.58)');
        ctx.beginPath(); ctx.arc(a.x, a.y, pd < 155 ? 2.4 : 1.4, 0, Math.PI * 2); ctx.fill();
      }
      if (!reduce) requestAnimationFrame(frame);
    };
    resize();
    frame();
    window.addEventListener('resize', resize, { passive: true });
    window.addEventListener('agentos-theme-change', () => { if (reduce) frame(); });
  }

  // 5. 5-Industry Interactive Conversation Simulator
  const simStream = document.getElementById('stream');
  if (simStream) {
    const scenarios = [
      {
        title: 'AgentOS · Real estate',
        outcome: '4/4 search fields verified · Viewing queued in CRM',
        turns: [
          ['user', 'Hi, I’m looking for a 2BR in Dubai Marina.'],
          ['ai', 'Happy to help. Is this to rent or buy?'],
          ['user', 'Buy, up to AED 2.4M.'],
          ['ai', 'Marina Gate T1 (AED 2.25M) matches your criteria. Shall I book a viewing tomorrow at 4 PM?'],
        ],
      },
      {
        title: 'AgentOS · Medical',
        outcome: 'Specialty, day & preferred slot structured for reception',
        turns: [
          ['user', 'Can I see a dentist this week?'],
          ['ai', 'Of course. Which day suits you best?'],
          ['user', 'Thursday afternoon.'],
          ['ai', 'Noted. Dr. Ayesha has 3:30 PM open on Thursday. Should I reserve it under your number?'],
        ],
      },
      {
        title: 'AgentOS · Hospitality',
        outcome: 'Check-in dates & guest count handed to reservations',
        turns: [
          ['user', 'Do you have a room this weekend?'],
          ['ai', 'Let me help. How many guests will be staying?'],
          ['user', 'Two adults, Friday to Sunday.'],
          ['ai', 'Our Marina Panorama Suite is available with late checkout. Want me to hold the booking?'],
        ],
      },
      {
        title: 'AgentOS · Restaurants',
        outcome: 'Party size, time & seating preference saved',
        turns: [
          ['user', 'Table for 6 tonight at 8:30 PM please.'],
          ['ai', 'We’d love to host you. Indoor dining or the Marina terrace?'],
          ['user', 'Terrace please.'],
          ['ai', 'Request confirmed for 6 guests at 8:30 PM on the terrace. See you tonight!'],
        ],
      },
      {
        title: 'AgentOS · Accounting',
        outcome: 'Entity type & headcount organised for advisor',
        turns: [
          ['user', 'We need help with UAE Corporate Tax registration.'],
          ['ai', 'Glad to assist. Is your company Mainland (DED) or a Free Zone entity?'],
          ['user', 'DMCC Free Zone, 14 staff.'],
          ['ai', 'Got it. I’ve organised your DMCC intake file and scheduled an advisor call tomorrow at 11 AM.'],
        ],
      },
    ];
    let current = 0;
    const renderScenario = (idx) => {
      current = idx;
      document.querySelectorAll('[data-sim-idx]').forEach((b) => {
        const active = Number(b.dataset.simIdx) === idx;
        b.setAttribute('aria-selected', String(active));
        b.classList.toggle('active', active);
      });
      const s = scenarios[idx];
      const t = document.getElementById('chat-title');
      const o = document.getElementById('chat-outcome');
      if (t) t.textContent = s.title;
      if (o) o.textContent = s.outcome;
      simStream.innerHTML = s.turns
        .map(([who, msg], i) => `<div class="bubble ${who === 'ai' ? 'ai' : ''}" style="animation-delay:${i * 0.1}s">${msg}</div>`)
        .join('');
    };
    document.querySelectorAll('[data-sim-idx]').forEach((b) =>
      b.addEventListener('click', () => renderScenario(Number(b.dataset.simIdx)))
    );
    document.getElementById('replay')?.addEventListener('click', () => renderScenario(current));
    renderScenario(0);
  }

  // 6. Possibility Rail Prev/Next + Smooth Pointer Drag
  const rail = document.getElementById('possibilityRail');
  if (rail) {
    document.getElementById('railPrev')?.addEventListener('click', () =>
      rail.scrollBy({ left: -340, behavior: reduce ? 'auto' : 'smooth' })
    );
    document.getElementById('railNext')?.addEventListener('click', () =>
      rail.scrollBy({ left: 340, behavior: reduce ? 'auto' : 'smooth' })
    );
    let dragging = false, startX = 0, startLeft = 0;
    rail.addEventListener('pointerdown', (e) => {
      if (e.pointerType !== 'mouse') return;
      dragging = true; startX = e.clientX; startLeft = rail.scrollLeft;
      rail.classList.add('dragging');
    });
    window.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      rail.scrollLeft = startLeft - (e.clientX - startX);
    });
    window.addEventListener('pointerup', () => {
      if (!dragging) return;
      dragging = false; rail.classList.remove('dragging');
    });
  }

  // 7. AED / USD Pricing Switch
  document.querySelectorAll('[data-cur]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const cur = btn.dataset.cur;
      document.querySelectorAll('[data-cur]').forEach((b) => b.classList.toggle('active', b.dataset.cur === cur));
      document.querySelectorAll('[data-aed]').forEach((el) => {
        el.textContent = cur === 'AED' ? el.dataset.aed : el.dataset.usd;
      });
    });
  });

  // 8. Blog Category Filter & Live Search
  const blogGrid = document.getElementById('dkBlogGrid');
  if (blogGrid) {
    const searchInput = document.getElementById('dkBlogSearch');
    let activeCat = blogGrid.dataset.initialCat || 'all';
    const applyFilter = () => {
      const q = (searchInput?.value || '').trim().toLowerCase();
      let shown = 0;
      blogGrid.querySelectorAll('[data-post-card]').forEach((card) => {
        const catOk = activeCat === 'all' || card.dataset.cat === activeCat;
        const textOk = !q || (card.dataset.search || '').includes(q);
        const visible = catOk && textOk;
        card.style.display = visible ? '' : 'none';
        if (visible) shown++;
      });
      const emptyEl = document.getElementById('dkBlogEmpty');
      if (emptyEl) emptyEl.hidden = shown > 0;
    };
    document.querySelectorAll('[data-blog-cat]').forEach((pill) => {
      pill.addEventListener('click', () => {
        activeCat = pill.dataset.blogCat;
        document.querySelectorAll('[data-blog-cat]').forEach((p) =>
          p.classList.toggle('active', p.dataset.blogCat === activeCat)
        );
        applyFilter();
      });
    });
    searchInput?.addEventListener('input', applyFilter);
    applyFilter();
  }

  // 9. Universal Enquiry Dialog
  const dialog = document.getElementById('dkEnquiryDialog');
  const form = document.getElementById('dkEnquiryForm');
  if (dialog && form) {
    const meta = {
      demo: ['Book a live AgentOS demo', 'Tell us your industry and workflows — our Dubai team will walk you through a live workspace.'],
      access: ['Request early access', 'Share your company details for priority AgentOS onboarding.'],
      early_bird: ['Join Early Bird Access', 'Lock in launch pricing and priority onboarding before public billing opens.'],
      business: ['Discuss Enterprise deployment', 'Custom e& / du SIP trunking, dedicated PostgreSQL clusters, and custom Agent Guides.'],
      investor: ['Investor & strategic relations', 'Connect directly with Nextio Branding Co. leadership in Dubai, UAE.'],
    };
    document.querySelectorAll('[data-open-dialog]').forEach((el) => {
      el.addEventListener('click', (e) => {
        e.preventDefault();
        const kind = el.dataset.openDialog || 'demo';
        const [title, sub] = meta[kind] || meta.demo;
        form.reset();
        document.getElementById('dkDlgType').value = kind;
        document.getElementById('dkDlgTitle').textContent = title;
        document.getElementById('dkDlgSub').textContent = sub;
        document.getElementById('dkDlgAlert').hidden = true;
        if (typeof dialog.showModal === 'function') dialog.showModal();
        else dialog.setAttribute('open', '');
      });
    });
    dialog.querySelector('[data-close-dialog]')?.addEventListener('click', () => dialog.close?.());
    dialog.addEventListener('click', (e) => { if (e.target === dialog) dialog.close?.(); });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const alertBox = document.getElementById('dkDlgAlert');
      const btn = form.querySelector('button[type="submit"]');
      btn.disabled = true; alertBox.hidden = true;
      try {
        const r = await fetch('/api/public/enquiries', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(Object.fromEntries(new FormData(form).entries())),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || 'Unable to submit request.');
        alertBox.className = 'dk-alert success';
        alertBox.textContent = '✓ Request received! Our Dubai team will reach out shortly.';
        alertBox.hidden = false;
        form.reset();
      } catch (err) {
        alertBox.className = 'dk-alert error';
        alertBox.textContent = err.message || 'Submission failed. Please try again.';
        alertBox.hidden = false;
      } finally { btn.disabled = false; }
    });
  }

  // 10. Dedicated /contact Form
  const contactForm = document.getElementById('dkContactForm');
  if (contactForm) {
    contactForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const alertBox = document.getElementById('dkContactAlert');
      const btn = contactForm.querySelector('button[type="submit"]');
      btn.disabled = true; alertBox.hidden = true;
      try {
        const r = await fetch('/api/public/enquiries', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(Object.fromEntries(new FormData(contactForm).entries())),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || 'Unable to send message.');
        alertBox.className = 'dk-alert success';
        alertBox.textContent = '✓ Thank you! Your message has been logged with Nextio Dubai.';
        alertBox.hidden = false;
        contactForm.reset();
      } catch (err) {
        alertBox.className = 'dk-alert error';
        alertBox.textContent = err.message || 'Unable to send message.';
        alertBox.hidden = false;
      } finally { btn.disabled = false; }
    });
  }

  // 11. Pricing Early Bird Launch Form
  const earlyBirdForm = document.getElementById('dkEarlyBirdForm');
  if (earlyBirdForm) {
    const planSelect = document.getElementById('dkEbPlan');
    document.querySelectorAll('[data-select-plan]').forEach((btn) => {
      btn.addEventListener('click', () => {
        if (planSelect && btn.dataset.selectPlan) planSelect.value = btn.dataset.selectPlan;
        document.getElementById('early-bird')?.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
        setTimeout(() => document.getElementById('dkEbName')?.focus({ preventScroll: true }), 350);
      });
    });
    earlyBirdForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const alertBox = document.getElementById('dkEbAlert');
      const btn = earlyBirdForm.querySelector('button[type="submit"]');
      const origText = btn.textContent;
      btn.disabled = true; btn.textContent = 'Reserving your spot…'; alertBox.hidden = true;
      try {
        const payload = Object.fromEntries(new FormData(earlyBirdForm).entries());
        const r = await fetch('/api/public/enquiries', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || 'Unable to submit early bird request.');
        alertBox.className = 'dk-alert success';
        alertBox.textContent = '✓ You’re on the Early Bird list! Our Dubai team will contact you first with launch pricing.';
        alertBox.hidden = false;
        earlyBirdForm.reset();
        if (planSelect) planSelect.value = payload.interest || 'Growth';
      } catch (err) {
        alertBox.className = 'dk-alert error';
        alertBox.textContent = err.message || 'Submission failed. Please try again.';
        alertBox.hidden = false;
      } finally { btn.disabled = false; btn.textContent = origText; }
    });
  }
})();
