class AgentOSWebsiteBrainClient {
  constructor({ tenantSlug, baseUrl = '' }) {
    if (!tenantSlug) {
      throw new Error('tenantSlug is required.');
    }

    this.tenantSlug = tenantSlug;
    this.baseUrl = String(baseUrl || '').replace(/\/$/, '');
    this.storageKey = `agentos.websiteBrain.${tenantSlug}`;
  }

  _url(path) {
    return `${this.baseUrl}/t/${this.tenantSlug}/api/website-brain${path}`;
  }

  _loadStored() {
    try {
      return JSON.parse(
        localStorage.getItem(this.storageKey) || 'null'
      );
    } catch {
      return null;
    }
  }

  _saveStored(value) {
    localStorage.setItem(
      this.storageKey,
      JSON.stringify(value)
    );
  }

  clearLocalSession() {
    localStorage.removeItem(this.storageKey);
  }

  async createSession({ visitorId = null, identity = null } = {}) {
    const response = await fetch(
      this._url('/session'),
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({
          visitor_id: visitorId,
          identity
        })
      }
    );

    const payload = await response.json();

    if (!response.ok) {
      throw new Error(
        payload.detail || 'Unable to create website session.'
      );
    }

    this._saveStored({
      session_id: payload.id,
      session_token: payload.session_token,
      visitor_id: payload.visitor_id
    });

    return payload;
  }

  async ensureSession() {
    const stored = this._loadStored();

    if (!stored?.session_id || !stored?.session_token) {
      throw new Error('Name, phone and email are required before starting chat. Call createSession({identity}) first.');
    }

    try {
      await this.getSession();
      return stored;
    } catch {
      this.clearLocalSession();
      throw new Error('Session expired. Please submit the contact form again.');
    }
  }

  async getSession() {
    const stored = this._loadStored();

    if (!stored?.session_id || !stored?.session_token) {
      throw new Error('No Website Brain session exists.');
    }

    const response = await fetch(
      this._url(`/${stored.session_id}`),
      {
        headers: {
          'X-AgentOS-Session-Token':
            stored.session_token
        }
      }
    );

    const payload = await response.json();

    if (!response.ok) {
      throw new Error(
        payload.detail || 'Unable to load website session.'
      );
    }

    return payload;
  }

  async sendMessage(message) {
    const clean = String(message || '').trim();

    if (!clean) {
      throw new Error('Message is required.');
    }

    await this.ensureSession();

    const stored = this._loadStored();

    const response = await fetch(
      this._url(`/${stored.session_id}/message`),
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-AgentOS-Session-Token':
            stored.session_token
        },
        body: JSON.stringify({
          message: clean
        })
      }
    );

    const payload = await response.json();

    if (!response.ok) {
      throw new Error(
        payload.detail || 'Unable to store website message.'
      );
    }

    return payload;
  }
}

window.AgentOSWebsiteBrainClient =
  AgentOSWebsiteBrainClient;
