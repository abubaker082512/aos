(() => {
  const gate = () => document.getElementById('brainIdentityGate');
  const form = () => document.getElementById('brainIdentityForm');
  const error = () => document.getElementById('brainGateError');
  const countrySelect = () => document.getElementById('brainGateCountry');
  const phoneInput = () => document.getElementById('brainGatePhone');
  const countryRule = () => {
    const select = countrySelect();
    const option = select?.selectedOptions[0];
    return {
      option,
      code: select?.value || '+971',
      min: Number(option?.dataset.min || 9),
      max: Number(option?.dataset.max || 9),
      groups: String(option?.dataset.groups || '2,3,4').split(',').map(Number)
    };
  };
  const cleanPhoneDigits = (value, max, callingCode = '') => {
    let digits = String(value || '').replace(/\D/g, '');
    const codeDigits = String(callingCode).replace(/\D/g, '');
    if (codeDigits && digits.length > max && digits.startsWith(codeDigits)) digits = digits.slice(codeDigits.length);
    if (digits.length > max && digits.startsWith('0') && digits.length <= max + 1) digits = digits.slice(1);
    return digits.slice(0, max);
  };
  const formatPhone = (digits, groups) => {
    const chunks = [];
    let offset = 0;
    for (const size of groups) {
      if (offset >= digits.length) break;
      chunks.push(digits.slice(offset, offset + size));
      offset += size;
    }
    if (offset < digits.length) chunks.push(digits.slice(offset));
    return chunks.join(' ');
  };
  const formatPhoneField = () => {
    const input = phoneInput();
    if (!input) return;
    const rule = countryRule();
    const inputDigits = cleanPhoneDigits(input.value, rule.max, rule.code);
    input.value = formatPhone(inputDigits, rule.groups);
    const exampleDigits = rule.code === '+971' ? '501234567' : '123456789012'.slice(0, rule.max);
    const example = formatPhone(exampleDigits.slice(0, rule.max), rule.groups);
    input.placeholder = example;
  };
  window.AgentOSOpenBrainGate = () => {
    const el = gate();
    if (el) {
      el.hidden = false;
      document.getElementById('brainInput')?.setAttribute('disabled', 'disabled');
    }
  };
  window.AgentOSCloseBrainGate = () => {
    const el = gate();
    if (el) el.hidden = true;
    const chatErr = document.getElementById('brainChatError');
    if (chatErr) chatErr.innerHTML = '';
    const input = document.getElementById('brainInput');
    if (input) input.disabled = false;
  };
  document.addEventListener('DOMContentLoaded', () => {
    document.getElementById('brainGateClose')?.addEventListener('click', window.AgentOSCloseBrainGate);
    document.getElementById('brainGateSkip')?.addEventListener('click', () => {
      window.AgentOSCloseBrainGate();
      const cfg = document.querySelector('.brain-side details');
      if (cfg) cfg.open = true;
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && gate() && !gate().hidden) window.AgentOSCloseBrainGate();
    });
    countrySelect()?.addEventListener('change', formatPhoneField);
    phoneInput()?.addEventListener('input', formatPhoneField);
    form()?.addEventListener('submit', async event => {
      event.preventDefault();
      const name = document.getElementById('brainGateName').value.trim();
      const rule = countryRule();
      const rawPhone = phoneInput()?.value.trim() || '';
      const phoneDigits = cleanPhoneDigits(rawPhone, rule.max, rule.code);
      const phone = `${rule.code}${phoneDigits}`;
      const email = document.getElementById('brainGateEmail').value.trim();
      const err = error();
      err.hidden = true;
      if (name.length < 2) {
        err.textContent = 'Please enter your Full Name.';
        err.hidden = false;
        return;
      }
      if (!/^[+()\d\s.-]+$/.test(rawPhone) || phoneDigits.length < rule.min || phoneDigits.length > rule.max) {
        err.textContent = `Enter a valid ${rule.option?.textContent.split(' (+')[0] || 'phone'} number using ${rule.min === rule.max ? rule.min : `${rule.min}–${rule.max}`} digits.`;
        err.hidden = false;
        phoneInput()?.focus();
        return;
      }
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
        err.textContent = 'Please enter a valid email address.';
        err.hidden = false;
        return;
      }
      const button = document.getElementById('brainGateStart');
      button.disabled = true;
      button.textContent = 'Saving your details…';
      try {
        if (typeof window.AgentOSStartBrainWithIdentity !== 'function') throw new Error('Chat is not ready. Please refresh.');
        await window.AgentOSStartBrainWithIdentity({full_name:name, phone, email});
        gate().hidden = true;
        const chatErr = document.getElementById('brainChatError');
        if (chatErr) chatErr.innerHTML = '';
        const input = document.getElementById('brainInput');
        if (input) {input.disabled = false; input.focus();}
      } catch (e) {
        err.textContent = e.message || 'Unable to start chat. Please try again.';
        err.hidden = false;
      } finally {
        button.disabled = false;
        button.textContent = 'Start conversation';
      }
    });
  });
})();
