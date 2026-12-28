/* AgentOS by Nextio — Dark Cinematic Website Interactive Runtime */
(() => {
  'use strict';

  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // 1. Scroll progress line
  const progressBar = document.getElementById('dkProgressBar');
  if (progressBar) {
    window.addEventListener('scroll', () => {
      const h = document.documentElement.scrollHeight - window.innerHeight;
      const p = h > 0 ? Math.min(1, Math.max(0, window.scrollY / h)) : 0;
      progressBar.style.transform = `scaleX(${p})`;
    }, { passive: true });
  }

  // 2. Mobile navigation drawer
  const mobBtn = document.getElementById('dkMobileBtn');
  const mobDrawer = document.getElementById('dkMobileDrawer');
  if (mobBtn && mobDrawer) {
    mobBtn.addEventListener('click', () => {
      const open = mobDrawer.classList.toggle('open');
      mobBtn.setAttribute('aria-expanded', String(open));
    });
    mobDrawer.querySelectorAll('a').forEach((a) => {
      a.addEventListener('click', () => {
        mobDrawer.classList.remove('open');
        mobBtn.setAttribute('aria-expanded', 'false');
      });
    });
  }

  // 3. Subtle card cursor glow
  if (!reduced && window.matchMedia('(pointer: fine)').matches) {
    window.addEventListener('pointermove', (e) => {
      document.querySelectorAll('.dk-card.hoverable').forEach((card) => {
        const r = card.getBoundingClientRect();
        if (e.clientY < r.top - 120 || e.clientY > r.bottom + 120) return;
        card.style.setProperty('--mx', `${e.clientX - r.left}px`);
        card.style.setProperty('--my', `${e.clientY - r.top}px`);
      });
    }, { passive: true });
  }

  // 4. Cursor-reactive living constellation canvas
  const canvas = document.getElementById('dkConstellation');
  if (canvas && !reduced) {
    const ctx = canvas.getContext('2d');
    if (ctx) {
      let w = 0, h = 0, nodes = [], raf = 0, running = true;
      const pointer = { x: 0, y: 0, active: false };
      const resize = () => {
        w = window.innerWidth;
        h = window.innerHeight;
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        const count = Math.min(92, Math.max(38, Math.round((w * h) / 21000)));
        nodes = Array.from({ length: count }, () => ({
          x: Math.random() * w,
          y: Math.random() * h,
          vx: (Math.random() - 0.5) * 0.28,
          vy: (Math.random() - 0.5) * 0.28,
          r: 0.9 + Math.random() * 0.9,
        }));
      };
      const tick = () => {
        if (!running) return;
        ctx.clearRect(0, 0, w, h);
        const maxDist = Math.min(148, Math.max(105, w * 0.1));
        for (const n of nodes) {
          n.x += n.vx;
          n.y += n.vy;
          if (n.x < 0 || n.x > w) n.vx *= -1;
          if (n.y < 0 || n.y > h) n.vy *= -1;
        }
        for (let i = 0; i < nodes.length; i++) {
          const a = nodes[i];
          for (let j = i + 1; j < nodes.length; j++) {
            const b = nodes[j];
            const d = Math.hypot(a.x - b.x, a.y - b.y);
            if (d < maxDist) {
              ctx.strokeStyle = `rgba(66, 178, 255, ${((1 - d / maxDist) * 0.24).toFixed(3)})`;
              ctx.lineWidth = 0.7;
              ctx.beginPath();
              ctx.moveTo(a.x, a.y);
              ctx.lineTo(b.x, b.y);
              ctx.stroke();
            }
          }
          if (pointer.active) {
            const pd = Math.hypot(a.x - pointer.x, a.y - pointer.y);
            if (pd < 180) {
              ctx.strokeStyle = `rgba(101, 233, 255, ${((1 - pd / 180) * 0.36).toFixed(3)})`;
              ctx.lineWidth = 0.85;
              ctx.beginPath();
              ctx.moveTo(a.x, a.y);
              ctx.lineTo(pointer.x, pointer.y);
              ctx.stroke();
            }
          }
          ctx.fillStyle = 'rgba(115, 206, 255, 0.58)';
          ctx.beginPath();
          ctx.arc(a.x, a.y, a.r, 0, Math.PI * 2);
          ctx.fill();
        }
        raf = requestAnimationFrame(tick);
      };
      window.addEventListener('resize', resize, { passive: true });
      window.addEventListener('pointermove', (e) => { pointer.x = e.clientX; pointer.y = e.clientY; pointer.active = true; }, { passive: true });
      document.addEventListener('pointerleave', () => { pointer.active = false; });
      document.addEventListener('visibilitychange', () => {
        running = !document.hidden;
        if (running) { cancelAnimationFrame(raf); raf = requestAnimationFrame(tick); }
        else cancelAnimationFrame(raf);
      });
      resize();
      raf = requestAnimationFrame(tick);
    }
  }

  // 5. Home 5-Industry Conversation Simulator
  const simStream = document.getElementById('dkSimStream');
  if (simStream) {
    const scenarios = [
      {
        title: 'AgentOS · Real estate',
        sub: 'WhatsApp & Website Brain · Live CRM',
        outcome: '4/4 search fields verified · Viewing queued in CRM',
        turns: [
          ['user', 'Hi, I’m looking for a 2BR in Dubai Marina.'],
          ['agent', 'Happy to help. Is this to rent or buy?'],
          ['user', 'Buy, up to AED 2.4M.'],
          ['agent', 'Marina Gate T1 (AED 2.25M) matches your criteria. Shall I book a viewing tomorrow at 4 PM?'],
        ],
      },
      {
        title: 'AgentOS · Medical',
        sub: 'Patient intake & appointment triage',
        outcome: 'Specialty, day & preferred slot structured for reception',
        turns: [
          ['user', 'Can I see a dentist this week?'],
          ['agent', 'Of course. Which day suits you best?'],
          ['user', 'Thursday afternoon.'],
          ['agent', 'Noted. Dr. Ayesha has 3:30 PM open on Thursday. Should I reserve it under your number?'],
        ],
      },
      {
        title: 'AgentOS · Hospitality',
        sub: 'Guest concierge & booking requests',
        outcome: 'Check-in dates & guest count handed to reservations',
        turns: [
          ['user', 'Do you have a room this weekend?'],
          ['agent', 'Let me help. How many guests will be staying?'],
          ['user', 'Two adults, Friday to Sunday.'],
          ['agent', 'Our Marina Panorama Suite is available with late checkout. Want me to hold the booking?'],
        ],
      },
      {
        title: 'AgentOS · Restaurants',
        sub: 'Table requests & menu questions',
        outcome: 'Party size, time & seating preference saved',
        turns: [
          ['user', 'Table for 6 tonight at 8:30 PM please.'],
          ['agent', 'We’d love to host you. Indoor dining or the Marina terrace?'],
          ['user', 'Terrace please.'],
          ['agent', 'Request confirmed for 6 guests at 8:30 PM on the terrace. See you tonight!'],
        ],
      },
      {
        title: 'AgentOS · Accounting',
        sub: 'UAE Corporate Tax & client intake',
        outcome: 'Entity type & headcount organised for advisor',
        turns: [
          ['user', 'We need help with UAE Corporate Tax registration.'],
          ['agent', 'Glad to assist. Is your company Mainland (DED) or a Free Zone entity?'],
          ['user', 'DMCC Free Zone, 14 staff.'],
          ['agent', 'Got it. I’ve organised your DMCC intake file and scheduled an advisor call tomorrow at 11 AM.'],
        ],
      },
    ];
    let current = 0;
    const renderScenario = (idx) => {
      current = idx;
      document.querySelectorAll('[data-sim-idx]').forEach((b) =>
        b.classList.toggle('active', Number(b.dataset.simIdx) === idx)
      );
      const s = scenarios[idx];
      const t = document.getElementById('dkSimTitle');
      const sub = document.getElementById('dkSimSub');
      const out = document.getElementById('dkSimOutcome');
      if (t) t.textContent = s.title;
      if (sub) sub.textContent = s.sub;
      if (out) out.textContent = s.outcome;
      simStream.innerHTML = s.turns
        .map(([who, msg], i) => `<div class="dk-msg ${who}" style="animation-delay:${i * 0.12}s">${msg}</div>`)
        .join('');
    };
    document.querySelectorAll('[data-sim-idx]').forEach((btn) =>
      btn.addEventListener('click', () => renderScenario(Number(btn.dataset.simIdx)))
    );
    document.getElementById('dkSimReplay')?.addEventListener('click', () => renderScenario(current));
    renderScenario(0);
  }

  // 6. Possibility Rail Prev/Next controls
  const rail = document.getElementById('dkPossibilityRail');
  if (rail) {
    document.getElementById('dkRailPrev')?.addEventListener('click', () =>
      rail.scrollBy({ left: -340, behavior: reduced ? 'auto' : 'smooth' })
    );
    document.getElementById('dkRailNext')?.addEventListener('click', () =>
      rail.scrollBy({ left: 340, behavior: reduced ? 'auto' : 'smooth' })
    );
  }

  // 7. AED / USD Pricing Toggle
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
        const textOk = !q || card.dataset.search.includes(q);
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

  // 9. Universal Enquiry Dialog (Book Demo / Early Access / Enterprise / Investor)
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
        document.getElementById('dkDlgType').value = kind;
        document.getElementById('dkDlgTitle').textContent = title;
        document.getElementById('dkDlgSub').textContent = sub;
        document.getElementById('dkDlgAlert').hidden = true;
        form.reset();
        document.getElementById('dkDlgType').value = kind;
        if (typeof dialog.showModal === 'function') dialog.showModal();
        else dialog.setAttribute('open', '');
      });
    });
    dialog.querySelector('[data-close-dialog]')?.addEventListener('click', () => {
      if (typeof dialog.close === 'function') dialog.close();
      else dialog.removeAttribute('open');
    });
    dialog.addEventListener('click', (e) => {
      if (e.target === dialog && typeof dialog.close === 'function') dialog.close();
    });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const alertBox = document.getElementById('dkDlgAlert');
      const btn = form.querySelector('button[type="submit"]');
      btn.disabled = true;
      alertBox.hidden = true;
      try {
        const payload = Object.fromEntries(new FormData(form).entries());
        const r = await fetch('/api/public/enquiries', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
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
      } finally {
        btn.disabled = false;
      }
    });
  }

  // 10. Dedicated /contact page form
  const contactForm = document.getElementById('dkContactForm');
  if (contactForm) {
    contactForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const alertBox = document.getElementById('dkContactAlert');
      const btn = contactForm.querySelector('button[type="submit"]');
      btn.disabled = true;
      alertBox.hidden = true;
      try {
        const payload = Object.fromEntries(new FormData(contactForm).entries());
        const r = await fetch('/api/public/enquiries', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || 'Unable to send message.');
        alertBox.className = 'dk-alert success';
        alertBox.textContent = '✓ Thank you! Your message has been logged with Nextio Dubai. We will respond within one business day.';
        alertBox.hidden = false;
        contactForm.reset();
      } catch (err) {
        alertBox.className = 'dk-alert error';
        alertBox.textContent = err.message || 'Unable to send message.';
        alertBox.hidden = false;
      } finally {
        btn.disabled = false;
      }
    });
  }

  // 11. Pricing page Early Bird launch form & plan pre-select buttons
  const earlyBirdForm = document.getElementById('dkEarlyBirdForm');
  if (earlyBirdForm) {
    const planSelect = document.getElementById('dkEbPlan');
    document.querySelectorAll('[data-select-plan]').forEach((btn) => {
      btn.addEventListener('click', () => {
        if (planSelect && btn.dataset.selectPlan) {
          planSelect.value = btn.dataset.selectPlan;
        }
        const section = document.getElementById('early-bird');
        if (section) section.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
        setTimeout(() => document.getElementById('dkEbName')?.focus({ preventScroll: true }), 350);
      });
    });

    earlyBirdForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const alertBox = document.getElementById('dkEbAlert');
      const btn = earlyBirdForm.querySelector('button[type="submit"]');
      const origText = btn.textContent;
      btn.disabled = true;
      btn.textContent = 'Reserving your spot…';
      alertBox.hidden = true;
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
      } finally {
        btn.disabled = false;
        btn.textContent = origText;
      }
    });
  }
})();
