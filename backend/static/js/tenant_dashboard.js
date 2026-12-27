const slug = document.body.dataset.tenantSlug;

const api = (path, options = {}) =>
  fetch(`/t/${slug}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options
  });

function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value ?? 0;
}

async function loadDashboard() {
  try {
    const response = await api("/api/dashboard/stats");
    const data = await response.json();

    if (!response.ok) {
      throw new Error(data.detail || "Unable to load dashboard.");
    }

    setText("propertiesStat", data.properties);
    setText("leadsStat", data.active_leads);
    setText("viewingsStat", data.viewings);
    setText("conversationsStat", data.conversations);
    setText("tasksStat", data.open_tasks);
    setText("activeUsersStat", data.active_users);

    setText("focusLeads", `${data.active_leads || 0} active`);
    setText("focusViewings", `${data.viewings || 0} scheduled`);
    setText("focusTasks", `${data.open_tasks || 0} tasks`);
    setText("focusConversations", `${data.conversations || 0} open`);
  } catch (error) {
    console.error(error);
  }
}

loadDashboard();
