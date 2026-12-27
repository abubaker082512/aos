(() => {
  const eyeIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2.2 12s3.3-6 9.8-6 9.8 6 9.8 6-3.3 6-9.8 6-9.8-6-9.8-6Z"></path><circle cx="12" cy="12" r="3"></circle></svg>';
  const eyeOffIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3l18 18M10.6 6.2A10.8 10.8 0 0 1 12 6c6.5 0 9.8 6 9.8 6a13.8 13.8 0 0 1-3.1 3.7M6.2 6.3C3.6 8 2.2 12 2.2 12s3.3 6 9.8 6c1.3 0 2.5-.3 3.5-.7"></path><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"></path></svg>';

  function attach(input) {
    if (input.dataset.passwordVisibilityAttached === 'true') return;
    input.dataset.passwordVisibilityAttached = 'true';

    const wrapper = document.createElement('span');
    wrapper.className = 'password-visibility-wrap';
    input.parentNode.insertBefore(wrapper, input);
    wrapper.appendChild(input);

    const button = document.createElement('button');
    button.className = 'password-visibility-toggle';
    button.type = 'button';
    button.setAttribute('aria-label', 'Show password');
    button.setAttribute('aria-pressed', 'false');
    button.title = 'Show password';
    button.disabled = input.disabled;
    button.innerHTML = eyeIcon;
    button.addEventListener('pointerdown', (event) => event.preventDefault());
    button.addEventListener('click', () => {
      const show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      button.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
      button.setAttribute('aria-pressed', String(show));
      button.title = show ? 'Hide password' : 'Show password';
      button.innerHTML = show ? eyeOffIcon : eyeIcon;
      input.focus({ preventScroll: true });
    });
    wrapper.appendChild(button);
  }

  function scan(root) {
    if (root instanceof HTMLInputElement && root.type === 'password') attach(root);
    if (root.querySelectorAll) root.querySelectorAll('input[type="password"]').forEach(attach);
  }

  scan(document);
  new MutationObserver((records) => {
    for (const record of records) {
      for (const node of record.addedNodes) {
        if (node.nodeType === Node.ELEMENT_NODE) scan(node);
      }
    }
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
