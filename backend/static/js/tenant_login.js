(() => {
  const form = document.getElementById('tenantLoginForm');
  if (!form) return;

  const slug = document.body.dataset.tenantSlug;
  const errorBox = document.getElementById('loginError');
  const button = form.querySelector('button[type="submit"]');

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    errorBox.hidden = true;
    button.disabled = true;
    const original = button.textContent;
    button.textContent = 'Signing in…';

    try {
      const response = await fetch(`/t/${encodeURIComponent(slug)}/api/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email: document.getElementById('email').value.trim(),
          password: document.getElementById('password').value,
        }),
      });

      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || 'Unable to sign in.');
      window.location.href = data.redirect || `/t/${slug}/`;
    } catch (error) {
      errorBox.textContent = error.message || 'Unable to sign in.';
      errorBox.hidden = false;
    } finally {
      button.disabled = false;
      button.textContent = original;
    }
  });
})();
