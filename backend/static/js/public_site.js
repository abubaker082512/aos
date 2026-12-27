/* AgentOS by Nextio — Public Site, Industry Simulator & Universal Auth Client */
(() => {
  'use strict';

  // Mobile Menu Drawer
  const mobBtn = document.getElementById('pubMobileBtn');
  const mobDrawer = document.getElementById('pubMobileDrawer');
  if (mobBtn && mobDrawer) {
    mobBtn.addEventListener('click', () => {
      const open = mobDrawer.classList.toggle('open');
      mobBtn.setAttribute('aria-expanded', String(open));
    });
  }

  // 5-Industry Conversation Simulator (Home Hero)
  const simMessages = document.getElementById('simMessages');
  if (simMessages) {
    const industries = [
      {
        title: 'AgentOS · Real Estate (Live CRM)',
        sub: 'WhatsApp & Website Brain · EN / عربي',
        outcome: '4/4 search fields verified · Viewing queued in CRM',
        turns: [
          ['user', 'Hi, I’m looking for a 2BR in Dubai Marina.'],
          ['agent', 'Happy to help! Is this to rent or buy, and what budget do you have in mind?'],
          ['user', 'Buy, up to AED 2.4M.'],
          ['agent', 'Found 2 verified listings—Marina Gate T1 (AED 2.25M) is active. Shall I book a viewing tomorrow at 4 PM?'],
        ],
      },
      {
        title: 'AgentOS · Medical & Clinics',
        sub: 'Patient Intake & Appointment Triage',
        outcome: 'Specialty, day & slot preference structured for reception',
        turns: [
          ['user', 'Can I see a dentist this week?'],
          ['agent', 'Of course. Which day suits you best—Thursday or Saturday?'],
          ['user', 'Thursday afternoon.'],
          ['agent', 'Noted! Dr. Ayesha has 3:30 PM open on Thursday. Shall I reserve it under your number?'],
        ],
      },
      {
        title: 'AgentOS · Hospitality',
        sub: '24/7 Guest Concierge & Room Enquiries',
        outcome: 'Dates & guest count captured · Reservation handoff ready',
        turns: [
          ['user', 'Do you have a sea-view suite this weekend?'],
          ['agent', 'Let me check right away. How many adults and children will be staying?'],
          ['user', 'Two adults, checking in Friday.'],
          ['agent', 'Our Marina Panorama Suite is available Friday–Sunday with late checkout. Ready to lock it in?'],
        ],
      },
      {
        title: 'AgentOS · Restaurants',
        sub: 'Table Bookings & Group Dining',
        outcome: 'Party size & terrace preference logged automatically',
        turns: [
          ['user', 'Table for 6 tonight at 8:30 PM please.'],
          ['agent', 'We’d love to host you! Would you prefer indoor dining or the Marina terrace?'],
          ['user', 'Terrace please.'],
          ['agent', 'Confirmed for 6 guests at 8:30 PM on the terrace. See you tonight!'],
        ],
      },
      {
        title: 'AgentOS · Accounting & Advisory',
        sub: 'UAE Corporate Tax & Client Intake',
        outcome: 'Trade license type & VAT scope organised for advisor',
        turns: [
          ['user', 'We need help registering for UAE Corporate Tax.'],
          ['agent', 'Glad to assist. Is your company Mainland (DED) or a UAE Free Zone entity?'],
          ['user', 'DMCC Free Zone, 14 employees.'],
          ['agent', 'Got it. I’ve organised your DMCC intake file and scheduled a 15-min advisor call tomorrow at 11 AM.'],
        ],
      },
    ];

    let activeIdx = 0;
    const renderSim = (idx) => {
      activeIdx = idx;
      document.querySelectorAll('[data-ind-idx]').forEach((btn) => {
        btn.classList.toggle('active', Number(btn.dataset.indIdx) === idx);
      });
      const item = industries[idx];
      const tEl = document.getElementById('simTitle');
      const sEl = document.getElementById('simSub');
      const oEl = document.getElementById('simOutcomeText');
      if (tEl) tEl.textContent = item.title;
      if (sEl) sEl.textContent = item.sub;
      if (oEl) oEl.textContent = item.outcome;
      simMessages.innerHTML = item.turns
        .map(
          ([who, txt], i) =>
            `<div class="sim-msg ${who}" style="animation-delay:${i * 0.12}s">${txt}</div>`
        )
        .join('');
    };

    document.querySelectorAll('[data-ind-idx]').forEach((btn) => {
      btn.addEventListener('click', () => renderSim(Number(btn.dataset.indIdx)));
    });
    const replayBtn = document.getElementById('simReplayBtn');
    if (replayBtn) replayBtn.addEventListener('click', () => renderSim(activeIdx));
    renderSim(0);
  }

  // 4-Tab Workspace Tour
  const tourBody = document.getElementById('tourBody');
  if (tourBody) {
    const tours = [
      {
        eyebrow: 'REAL ESTATE OPERATIONS',
        title: 'Excel Property Import, Pipeline & 1-Click Viewings',
        desc: 'Upload hundreds of listings via validated .xlsx sheets, track leads across pipeline stages, and turn AI Brain viewing requests into confirmed appointments in one click.',
        b1: 'Automatic phone deduplication & marketing consent tracking',
        b2: 'Pre-filled Confirm & Schedule Viewing modal',
        stats: [['Active Listings', '248'], ['CRM Leads', '1,420'], ['AI Viewings', '12']],
        rows: [
          ['Anam Ali · +971 50 323 2323', 'Marina Gate 2BR · Tomorrow 16:00', 'Confirm & Schedule', 'blue'],
          ['Khalid Al Mansoori · +971 55 891 4410', 'Dubai Hills 4BR Villa · Thu 11:30', 'CONFIRMED', 'ok'],
        ],
      },
      {
        eyebrow: 'OMNICHANNEL VOICE & CHAT',
        title: 'Unified Conversations Inbox & +971 Voice AI',
        desc: 'Review every Website Brain chat, WhatsApp thread, and recorded inbound/outbound phone call with transcripts, sensitive-data redaction, and browser Voice Test.',
        b1: 'Real-time topbar notification bell for hot leads',
        b2: 'Call recordings with manager-level audio redaction',
        stats: [['Conversations', '62'], ['Open Threads', '57'], ['Voice Latency', '< 1.2s']],
        rows: [
          ['Inbound Call · +971 4 550 9100', '02m 14s · Transcript & summary ready', 'Listen & Review', 'blue'],
          ['Website Brain · Creek Harbour 3BR', 'Lead linked · Assigned to Senior Agent', 'OPEN · ACTIVE', 'ok'],
        ],
      },
      {
        eyebrow: 'GOVERNED WHATSAPP OUTREACH',
        title: 'Consent-Checked Audiences & Manager Approvals',
        desc: 'Build dynamic segments from CRM leads or CSV imports, enforce marketing opt-in consent, and require Manager approval before outbound WhatsApp waves run.',
        b1: 'Maker-checker approval gate (Agent → Manager)',
        b2: 'Signed Twilio/Meta inbound reply webhooks',
        stats: [['Consented Leads', '3,840'], ['Opt-In Rate', '96.4%'], ['Pending Sign-Off', '2']],
        rows: [
          ['Q4 Palm Jumeirah Penthouse Wave', '310 VIP investors · Awaiting Manager', 'Approve Wave', 'blue'],
          ['Marina Rentals Follow-Up', '185 leads · 09:00–18:00 UAE window', 'READY OUTBOX', 'ok'],
        ],
      },
      {
        eyebrow: 'SELF-SERVE CHANNELS & RBAC',
        title: 'BYON +971 Vault, Team Invites & 28 Permissions',
        desc: 'Each company connects its own SIP/Twilio number, WhatsApp Business API, and 1-line Website Widget—governed by Owner, Manager, Agent, and Viewer roles.',
        b1: 'Fernet-encrypted per-company telephony vault',
        b2: '1-click signed team invite links (/invite/{token})',
        stats: [['Active Users', '5 / 10'], ['RBAC Permissions', '28'], ['Live Channels', '3']],
        rows: [
          ['UAE Voice Trunk (+971 4 XXX XXXX)', 'Fernet-encrypted · Webhook verified', 'CONNECTED', 'ok'],
          ['Website AI Widget (agentos_widget.js)', '1-line script embed for brokerage site', 'Copy Snippet', 'blue'],
        ],
      },
    ];

    document.querySelectorAll('[data-tour-idx]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const idx = Number(btn.dataset.tourIdx);
        document.querySelectorAll('[data-tour-idx]').forEach((b) =>
          b.classList.toggle('active', Number(b.dataset.tourIdx) === idx)
        );
        const t = tours[idx];
        tourBody.innerHTML = `
          <div style="display:grid;gap:14px">
            <span class="sci-eyebrow" style="color:var(--blue-700)">${t.eyebrow}</span>
            <h3 style="margin:0;font-size:24px;font-weight:800;color:var(--navy);letter-spacing:-0.03em">${t.title}</h3>
            <p style="margin:0;font-size:14.5px;color:var(--muted);line-height:1.7">${t.desc}</p>
            <div style="display:grid;gap:8px;font-size:13.5px;font-weight:600;color:var(--text)">
              <div><span style="color:var(--success)">✓</span> ${t.b1}</div>
              <div><span style="color:var(--success)">✓</span> ${t.b2}</div>
            </div>
          </div>
          <div style="background:#f7faff;border:1px solid var(--line);border-radius:16px;padding:20px;display:grid;gap:14px">
            <div class="grid-3" style="gap:12px">
              ${t.stats
                .map(
                  (s) =>
                    `<div style="background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px"><span style="font-size:11px;font-weight:700;color:var(--muted);display:block">${s[0]}</span><strong style="font-size:24px;color:var(--navy)">${s[1]}</strong></div>`
                )
                .join('')}
            </div>
            <div style="background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden">
              ${t.rows
                .map(
                  (r, i) =>
                    `<div style="padding:13px 16px;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;${
                      i ? 'border-top:1px solid #edf1f5' : ''
                    }"><div><strong style="display:block;font-size:13px;color:var(--navy)">${r[0]}</strong><span style="font-size:11.5px;color:var(--muted)">${r[1]}</span></div><span class="status-chip ${r[3]}">${r[2]}</span></div>`
                )
                .join('')}
            </div>
          </div>
        `;
      });
    });
  }

  // AED / USD Pricing Toggle
  document.querySelectorAll('[data-currency-btn]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const cur = btn.dataset.currencyBtn;
      document.querySelectorAll('[data-currency-btn]').forEach((b) => {
        const active = b.dataset.currencyBtn === cur;
        b.style.background = active ? 'var(--blue-700)' : 'transparent';
        b.style.color = active ? '#fff' : '#394b60';
      });
      document.querySelectorAll('[data-price-aed]').forEach((el) => {
        el.textContent = cur === 'AED' ? el.dataset.priceAed : el.dataset.priceUsd;
      });
    });
  });

  // Public Enquiry Modal (Demo / Early Access / Business / Investor)
  const enqModal = document.getElementById('pubEnquiryModal');
  const enqForm = document.getElementById('pubEnquiryForm');
  if (enqModal && enqForm) {
    const titles = {
      demo: ['Book a live AgentOS demo', 'Tell us what you want to see—we will walk you through a live UAE workspace.'],
      access: ['Request guided early access', 'Share your company & industry details for priority Nextio onboarding.'],
      business: ['Discuss Enterprise deployment', 'Custom e& / du SIP trunking, dedicated RDS clusters, and multi-branch setups.'],
      investor: ['Investor & strategic relations', 'Connect directly with Nextio Branding Co. leadership in Dubai.'],
    };

    document.querySelectorAll('[data-open-enquiry]').forEach((trigger) => {
      trigger.addEventListener('click', (e) => {
        e.preventDefault();
        const kind = trigger.dataset.openEnquiry || 'demo';
        const [title, sub] = titles[kind] || titles.demo;
        document.getElementById('enqTypeInput').value = kind;
        document.getElementById('enqModalTitle').textContent = title;
        document.getElementById('enqModalSub').textContent = sub;
        document.getElementById('enqAlert').hidden = true;
        enqForm.reset();
        document.getElementById('enqTypeInput').value = kind;
        enqModal.hidden = false;
      });
    });

    document.querySelectorAll('[data-close-enquiry]').forEach((b) =>
      b.addEventListener('click', () => {
        enqModal.hidden = true;
      })
    );

    enqForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const alertEl = document.getElementById('enqAlert');
      const btn = enqForm.querySelector('button[type="submit"]');
      btn.disabled = true;
      try {
        const payload = Object.fromEntries(new FormData(enqForm).entries());
        const r = await fetch('/api/public/enquiries', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || 'Unable to submit request.');
        alertEl.className = 'alert-box success';
        alertEl.textContent = '✓ Request received! Our Dubai team will reach out shortly.';
        alertEl.hidden = false;
        enqForm.reset();
      } catch (err) {
        alertEl.className = 'alert-box error';
        alertEl.textContent = err.message;
        alertEl.hidden = false;
      } finally {
        btn.disabled = false;
      }
    });
  }
})();
