(() => {
  'use strict';
  const script = document.currentScript;
  if (!script) return;
  const slug = script.dataset.tenant || '';
  if (!slug) return;
  const title = script.dataset.title || 'AgentOS Assistant';
  const color = script.dataset.color || '#0176d3';
  const origin = new URL(script.src, location.href).origin;

  const host = document.createElement('div');
  host.id = 'agentos-widget-host';
  document.body.appendChild(host);
  const shadow = host.attachShadow({ mode: 'open' });

  shadow.innerHTML = `
    <style>
      *{box-sizing:border-box;font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
      .launcher{position:fixed;right:20px;bottom:20px;z-index:2147483000;width:58px;height:58px;border-radius:50%;border:0;background:${color};color:#fff;font-size:24px;cursor:pointer;box-shadow:0 12px 30px rgba(11,31,58,.24);display:grid;place-items:center}
      .panel{position:fixed;right:20px;bottom:90px;z-index:2147483000;width:min(370px,calc(100vw - 32px));height:520px;max-height:calc(100vh - 110px);background:#fff;border:1px solid #dbe5ef;border-radius:18px;box-shadow:0 24px 60px rgba(11,31,58,.22);display:none;flex-direction:column;overflow:hidden}
      .panel.open{display:flex}
      .head{background:${color};color:#fff;padding:14px 16px;display:flex;align-items:center;justify-content:space-between}
      .head strong{font-size:14px;display:block}.head small{font-size:11px;opacity:.85}
      .close{background:rgba(255,255,255,.18);border:0;color:#fff;width:30px;height:30px;border-radius:8px;font-size:18px;cursor:pointer}
      .msgs{flex:1;overflow:auto;padding:14px;background:#f4f7fb;display:flex;flex-direction:column;gap:10px}
      .b{max-width:85%;padding:10px 12px;border-radius:12px;font-size:13px;line-height:1.45;white-space:pre-wrap}
      .b.ai{align-self:flex-start;background:#fff;border:1px solid #dbe5ef;color:#24364b}
      .b.user{align-self:flex-end;background:${color};color:#fff}
      .bar{display:flex;gap:8px;padding:10px;border-top:1px solid #dbe5ef;background:#fff}
      .bar input{flex:1;height:40px;border:1px solid #cfdbe7;border-radius:10px;padding:0 12px;font-size:13px;outline:none}
      .bar button{height:40px;padding:0 14px;border:0;border-radius:10px;background:${color};color:#fff;font-weight:700;cursor:pointer}
    </style>
    <button class="launcher" id="launch" aria-label="Open chat">💬</button>
    <section class="panel" id="panel">
      <header class="head"><div><strong>${title}</strong><small>Powered by AgentOS</small></div><button class="close" id="close" aria-label="Close">&times;</button></header>
      <div class="msgs" id="msgs"><div class="b ai">Hi! How can I help you today?</div></div>
      <form class="bar" id="form"><input id="inp" placeholder="Type your message…" required><button type="submit">Send</button></form>
    </section>
  `;

  const panel = shadow.getElementById('panel');
  const msgs = shadow.getElementById('msgs');
  const inp = shadow.getElementById('inp');
  let sessionId = null, token = null;

  function addBubble(text, cls) {
    const d = document.createElement('div');
    d.className = 'b ' + cls;
    d.textContent = text;
    msgs.appendChild(d);
    msgs.scrollTop = msgs.scrollHeight;
  }

  async function ensureSession() {
    if (sessionId && token) return;
    const r = await fetch(`${origin}/t/${encodeURIComponent(slug)}/api/website-brain/session`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({})
    });
    const d = await r.json();
    sessionId = d.session_id || d.id;
    token = d.session_token || d.public_token;
  }

  shadow.getElementById('launch').onclick = () => panel.classList.toggle('open');
  shadow.getElementById('close').onclick = () => panel.classList.remove('open');
  shadow.getElementById('form').onsubmit = async e => {
    e.preventDefault();
    const text = inp.value.trim();
    if (!text) return;
    inp.value = '';
    addBubble(text, 'user');
    try {
      await ensureSession();
      const r = await fetch(`${origin}/t/${encodeURIComponent(slug)}/api/website-brain/${encodeURIComponent(sessionId)}/message`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-AgentOS-Session-Token': token || '' },
        body: JSON.stringify({ message: text, session_token: token || '' }),
      });
      const d = await r.json();
      addBubble(d.brain_reply || d.reply || 'Thanks! Our team will follow up shortly.', 'ai');
    } catch {
      addBubble('Unable to reach assistant right now. Please try again.', 'ai');
    }
  };
})();
