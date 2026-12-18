const state = {
  view: "overview",
  page: 1,
  pageSize: 20,
  totalPages: 1,
  refreshTimer: null,
};

function esc(val) {
  if (val === null || val === undefined) return "";
  return String(val)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtTime(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return esc(iso);
  }
}

function statusBadge(status) {
  const s = (status || "PENDING").toUpperCase();
  const map = {
    COMPLETED: ["bg-success-subtle text-success border border-success", "✓ COMPLETED"],
    APPLIED: ["bg-success-subtle text-success border border-success", "✓ APPLIED"],
    CREATED: ["bg-success-subtle text-success border border-success", "✓ CREATED"],
    UPDATED: ["bg-success-subtle text-success border border-success", "✓ UPDATED"],
    FAILED: ["bg-danger-subtle text-danger border border-danger", "✕ FAILED"],
    PARTIAL: ["bg-warning-subtle text-dark border border-warning", "⚠ PARTIAL"],
    REVIEW_REQUIRED: ["bg-warning-subtle text-dark border border-warning", "⚑ REVIEW"],
    SKIPPED: ["bg-secondary-subtle text-secondary border border-secondary", "↷ SKIPPED"],
    NOT_REQUIRED: ["bg-light text-muted border", "— NOT REQ"],
    PENDING: ["bg-info-subtle text-info-emphasis border border-info", "… PENDING"],
  };
  const [cls, label] = map[s] || ["bg-light text-dark border", esc(s)];
  return `<span class="status-badge ${cls}">${label}</span>`;
}

function showAlert(msg, type = "danger") {
  const box = document.getElementById("alert-box");
  box.className = `alert alert-${type}`;
  box.textContent = msg;
  box.classList.remove("d-none");
  setTimeout(() => box.classList.add("d-none"), 6000);
}

function getAdminToken() {
  let token = sessionStorage.getItem("laya_admin_token") || "";
  if (!token) {
    token = prompt("Enter local Admin Token (ADMIN_TOKEN from .env):") || "";
    if (token) sessionStorage.setItem("laya_admin_token", token);
  }
  return token;
}

function buildFilterParams() {
  const params = new URLSearchParams();
  params.set("page", state.page);
  params.set("page_size", state.pageSize);
  const fields = {
    search: "f-search",
    category: "f-category",
    priority: "f-priority",
    analysis_status: "f-analysis",
    label_status: "f-label",
    calendar_status: "f-calendar",
    from_date: "f-from",
    to_date: "f-to",
  };
  for (const [k, id] of Object.entries(fields)) {
    const v = document.getElementById(id).value.trim();
    if (v) params.set(k, v);
  }
  return params;
}

async function loadSummary() {
  const from = document.getElementById("f-from").value;
  const to = document.getElementById("f-to").value;
  const p = new URLSearchParams();
  if (from) p.set("from_date", from);
  if (to) p.set("to_date", to);
  const res = await fetch(`/dashboard/summary?${p.toString()}`);
  if (!res.ok) throw new Error("Failed to load summary");
  const d = await res.json();
  document.getElementById("sum-fetched").textContent = d.total_fetched;
  document.getElementById("sum-analyzed").textContent = d.analysis_completed;
  document.getElementById("sum-labels").textContent = d.labels_applied;
  document.getElementById("sum-calendar").textContent = d.calendar_created;
  document.getElementById("sum-review").textContent = d.review_required;
  document.getElementById("sum-failed").textContent = d.failed_operations;
}

async function loadEmails() {
  const params = buildFilterParams();
  if (state.view === "failed" && !params.get("analysis_status") && !params.get("label_status") && !params.get("calendar_status")) {
    // Show failed items by fetching and filtering client-side if no specific status chosen
  }
  const res = await fetch(`/emails?${params.toString()}`);
  if (!res.ok) throw new Error("Failed to load emails");
  const data = await res.json();
  state.totalPages = data.total_pages || 1;
  document.getElementById("pagination-info").textContent = `Page ${data.page} of ${state.totalPages} (${data.total} emails)`;
  document.getElementById("btn-prev").disabled = data.page <= 1;
  document.getElementById("btn-next").disabled = data.page >= state.totalPages;

  let items = data.items || [];
  if (state.view === "failed") {
    items = items.filter(
      (i) => i.analysis_status === "FAILED" || i.label_status === "FAILED" || i.label_status === "PARTIAL" || i.calendar_status === "FAILED"
    );
  }

  const tbody = document.getElementById("emails-tbody");
  if (!items.length) {
    tbody.innerHTML = `<tr><td colspan="11" class="text-center py-4 text-muted">No emails match the current filters.</td></tr>`;
    return;
  }

  tbody.innerHTML = items
    .map(
      (e) => `
    <tr data-email-id="${e.id}">
      <td class="text-nowrap">${fmtTime(e.received_at)}</td>
      <td class="text-truncate" style="max-width:180px;" title="${esc(e.sender)}">${esc(e.sender)}</td>
      <td class="fw-semibold text-truncate" style="max-width:240px;" title="${esc(e.subject)}">${esc(e.subject || "(No subject)")}</td>
      <td>${esc(e.category || "—")}</td>
      <td>${esc(e.priority || "—")}</td>
      <td>${e.action_required ? "Yes" : "No"}</td>
      <td class="text-nowrap">${fmtTime(e.deadline)}</td>
      <td>${statusBadge(e.analysis_status)}</td>
      <td>${statusBadge(e.label_status)}</td>
      <td>${statusBadge(e.calendar_status)}</td>
      <td>${e.gmail_url ? `<a href="${esc(e.gmail_url)}" target="_blank" onclick="event.stopPropagation()">Gmail</a>` : "—"}</td>
    </tr>`
    )
    .join("");

  tbody.querySelectorAll("tr[data-email-id]").forEach((tr) => {
    tr.addEventListener("click", () => openDetail(tr.dataset.emailId));
  });
}

async function openDetail(emailId) {
  const modal = new bootstrap.Modal(document.getElementById("detailModal"));
  const body = document.getElementById("detail-body");
  body.innerHTML = "Loading...";
  modal.show();

  const [detailRes, labelsRes, eventsRes, historyRes] = await Promise.all([
    fetch(`/emails/${emailId}`),
    fetch(`/emails/${emailId}/labels`),
    fetch(`/emails/${emailId}/events`),
    fetch(`/emails/${emailId}/history`),
  ]);

  if (!detailRes.ok) {
    body.innerHTML = `<div class="alert alert-danger">Failed to load email detail.</div>`;
    return;
  }

  const d = await detailRes.json();
  const labels = (await labelsRes.json()).labels || [];
  const events = (await eventsRes.json()).events || [];
  const history = (await historyRes.json()).history || [];

  document.getElementById("detail-title").textContent = d.subject || "(No subject)";

  const a = d.analysis || {};
  const canRetryLabel = d.label_status === "FAILED" || d.label_status === "PARTIAL" || d.label_status === "PENDING";
  const canRetryCal = d.calendar_status === "FAILED" || d.calendar_status === "PENDING";

  body.innerHTML = `
    <div class="row g-3">
      <div class="col-md-6">
        <h6>Email Metadata</h6>
        <p class="mb-1"><strong>Sender:</strong> ${esc(d.sender)}</p>
        <p class="mb-1"><strong>Received:</strong> ${fmtTime(d.received_at)}</p>
        <p class="mb-1"><strong>Message ID:</strong> <code>${esc(d.gmail_message_id)}</code></p>
        <p class="mb-2"><strong>Thread ID:</strong> <code>${esc(d.gmail_thread_id)}</code></p>
        ${d.gmail_url ? `<a class="btn btn-sm btn-outline-primary" href="${esc(d.gmail_url)}" target="_blank">Open in Gmail</a>` : ""}
      </div>
      <div class="col-md-6">
        <div class="d-flex justify-content-between align-items-center mb-1">
          <h6 class="mb-0">AI Analysis</h6>
          <button class="btn btn-sm btn-outline-primary" onclick="reassessEmail(${d.id})">Reassess with Laya</button>
        </div>
        <p class="mb-1"><strong>Category:</strong> ${esc(a.category || "—")} | <strong>Priority:</strong> ${esc(a.priority || "—")}</p>
        <p class="mb-1"><strong>Action:</strong> ${esc(a.action_description || "none")} (Required: ${a.action_required ? "Yes" : "No"})</p>
        <p class="mb-1"><strong>Deadline:</strong> ${fmtTime(a.deadline)} (${esc(a.deadline_source || "UNKNOWN")})</p>
        <p class="mb-1"><strong>Model:</strong> ${esc(a.model_name || "—")} | <strong>Confidence:</strong> ${a.confidence ?? "—"}</p>
        <p class="small text-muted mb-1">${esc(a.confidence_note || "")}</p>
        ${a.review_reason ? `<div class="alert alert-warning py-1 px-2 small mb-0">Review reason: ${esc(a.review_reason)}</div>` : ""}
      </div>
    </div>
    <hr>
    <div class="d-flex justify-content-between align-items-center mb-2">
      <h6 class="mb-0">Gmail Labels</h6>
      ${canRetryLabel ? `<button class="btn btn-sm btn-warning" onclick="retryOp(${d.id}, 'GMAIL_LABEL')">Retry Label</button>` : ""}
    </div>
    ${labels.length ? `<table class="table table-sm"><thead><tr><th>Label</th><th>Gmail ID</th><th>Status</th><th>Applied</th><th>Error</th></tr></thead><tbody>
      ${labels.map((l) => `<tr><td>${esc(l.label_name)}</td><td><code>${esc(l.gmail_label_id || "—")}</code></td><td>${statusBadge(l.status)}</td><td>${fmtTime(l.applied_at)}</td><td class="text-danger small">${esc(l.error_message || "")}</td></tr>`).join("")}
    </tbody></table>` : `<p class="text-muted small">No label operations recorded.</p>`}
    <hr>
    <div class="d-flex justify-content-between align-items-center mb-2">
      <h6 class="mb-0">Calendar Events</h6>
      ${canRetryCal ? `<button class="btn btn-sm btn-warning" onclick="retryOp(${d.id}, 'CALENDAR')">Retry Calendar</button>` : ""}
    </div>
    ${events.length ? `<table class="table table-sm"><thead><tr><th>Title</th><th>Start</th><th>Status</th><th>Link</th><th>Error</th></tr></thead><tbody>
      ${events.map((ev) => `<tr><td>${esc(ev.event_title)}</td><td>${fmtTime(ev.event_start)}</td><td>${statusBadge(ev.event_status)}</td><td>${ev.event_url ? `<a href="${esc(ev.event_url)}" target="_blank">Open Event</a>` : "—"}</td><td class="text-danger small">${esc(ev.error_message || "")}</td></tr>`).join("")}
    </tbody></table>` : `<p class="text-muted small">No calendar events created.</p>`}
    <hr>
    <h6>Human Feedback &amp; Correction</h6>
    <div class="row g-2 align-items-end mb-2">
      <div class="col-md-3">
        <label class="form-label small mb-1">Category</label>
        <select id="fb-category" class="form-select form-select-sm">
          ${["ACTION_REQUIRED","INFORMATIONAL","MEETING","APPROVAL","FOLLOW_UP","FINANCIAL","PERSONAL","PROMOTIONAL","SECURITY","SPAM","action_required","technical","marketing","spam","other"]
            .map((c) => `<option value="${c}" ${(a.category || "").toLowerCase() === c.toLowerCase() ? "selected" : ""}>${c}</option>`).join("")}
        </select>
      </div>
      <div class="col-md-2">
        <label class="form-label small mb-1">Priority</label>
        <select id="fb-priority" class="form-select form-select-sm">
          ${["LOW","MEDIUM","HIGH","CRITICAL"].map((p) => `<option value="${p}" ${(a.priority || "MEDIUM") === p ? "selected" : ""}>${p}</option>`).join("")}
        </select>
      </div>
      <div class="col-md-3">
        <label class="form-label small mb-1">Action Description</label>
        <input id="fb-action" type="text" class="form-control form-control-sm" value="${esc(a.action_description || "none")}">
      </div>
      <div class="col-md-4">
        <label class="form-label small mb-1">Reason (optional)</label>
        <input id="fb-reason" type="text" class="form-control form-control-sm" placeholder="Why corrected?">
      </div>
    </div>
    <div class="d-flex gap-2 mb-2">
      <button class="btn btn-sm btn-outline-success" onclick="submitDetailFeedback(${d.id}, 'ACCEPTED')">Accept Prediction</button>
      <button class="btn btn-sm btn-primary" onclick="submitDetailFeedback(${d.id}, 'CORRECTED')">Save Correction &amp; Approve</button>
    </div>
    <hr>
    <h6>Processing Timeline</h6>
    <div>
      ${history.map((h) => `<div class="timeline-item">
        <div><strong>${esc(h.operation_type)}</strong> ${statusBadge(h.status)} <span class="text-muted small">(Attempt #${h.attempt_number}, ${esc(h.trigger_source)})</span></div>
        <div class="small text-muted">${fmtTime(h.started_at)} — ${esc(h.summary || "")}</div>
        ${h.error_message ? `<div class="small text-danger">${esc(h.error_code || "")}: ${esc(h.error_message)}</div>` : ""}
      </div>`).join("") || `<p class="text-muted small">No history recorded.</p>`}
    </div>
  `;
}

window.submitDetailFeedback = async function (emailId, source) {
  const token = getAdminToken();
  if (!token) return;
  const target = {
    category: document.getElementById("fb-category").value,
    priority: document.getElementById("fb-priority").value,
    action_description: document.getElementById("fb-action").value.trim(),
  };
  const reason = document.getElementById("fb-reason").value.trim() || null;
  const res = await fetch(`/emails/${emailId}/feedback/review`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "x-admin-token": token },
    body: JSON.stringify({ target, source, review_status: "APPROVED", reason }),
  });
  const data = await res.json();
  if (!res.ok) {
    showAlert(data.detail || "Failed to save feedback");
    return;
  }
  showAlert(`Feedback saved (${source}, status: ${data.review_status}).`, "success");
};

window.reassessEmail = async function (emailId) {
  const token = getAdminToken();
  if (!token) return;
  const res = await fetch(`/emails/${emailId}/reassess`, {
    method: "POST",
    headers: { "x-admin-token": token },
  });
  const data = await res.json();
  if (!res.ok) {
    showAlert(data.detail || "Reassess failed");
    return;
  }
  showAlert(`Reassessed: ${data.category} (${data.decision}), Label: ${data.label_status}, Calendar: ${data.calendar_status}`, "success");
  await refreshAll();
  await openDetail(emailId);
};

window.retryOp = async function (emailId, op) {
  const token = getAdminToken();
  if (!token) return;
  const res = await fetch(`/emails/${emailId}/retry`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "x-admin-token": token },
    body: JSON.stringify({ operations: [op] }),
  });
  const data = await res.json();
  if (!res.ok) {
    showAlert(data.detail || "Retry failed");
    return;
  }
  showAlert(`Retry completed: ${JSON.stringify(data.operations)}`, "success");
  await refreshAll();
  await openDetail(emailId);
};

async function loadStatus() {
  const res = await fetch("/dashboard/status");
  if (!res.ok) return;
  const s = await res.json();
  document.getElementById("status-body").innerHTML = `
    <dl class="row mb-0">
      <dt class="col-sm-3">Last Gmail Sync</dt><dd class="col-sm-9">${fmtTime(s.last_sync_at)}</dd>
      <dt class="col-sm-3">Ollama Available</dt><dd class="col-sm-9">${s.ollama_available ? "✓ Online" : "✕ Offline"}</dd>
      <dt class="col-sm-3">Configured Model</dt><dd class="col-sm-9"><code>${esc(s.model_name)}</code></dd>
      <dt class="col-sm-3">Display Timezone</dt><dd class="col-sm-9">${esc(s.timezone)}</dd>
      <dt class="col-sm-3">Calendar Policy</dt><dd class="col-sm-9">${esc(s.calendar_policy)}</dd>
      <dt class="col-sm-3">Sync Interval</dt><dd class="col-sm-9">${esc(s.sync_interval_seconds)}s</dd>
    </dl>`;
}

async function refreshAll() {
  try {
    if (state.view === "status") {
      await loadStatus();
    } else if (state.view === "training") {
      await loadTrainingView();
    } else {
      await Promise.all([loadSummary(), loadEmails()]);
    }
    document.getElementById("last-refreshed").textContent = `Last refreshed: ${new Date().toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" })}`;
  } catch (err) {
    showAlert(err.message || "Refresh failed");
  }
}

document.querySelectorAll(".nav-link[data-view]").forEach((el) => {
  el.addEventListener("click", (e) => {
    e.preventDefault();
    document.querySelectorAll(".nav-link[data-view]").forEach((n) => n.classList.remove("active"));
    el.classList.add("active");
    state.view = el.dataset.view;
    state.page = 1;
    const isStatus = state.view === "status";
    const isTraining = state.view === "training";
    const isEmailView = !isStatus && !isTraining;
    document.getElementById("summary-section").classList.toggle("d-none", !isEmailView);
    document.getElementById("filters-section").classList.toggle("d-none", !isEmailView);
    document.getElementById("emails-section").classList.toggle("d-none", !isEmailView);
    document.getElementById("status-section").classList.toggle("d-none", !isStatus);
    document.getElementById("training-section").classList.toggle("d-none", !isTraining);
    refreshAll();
  });
});

document.getElementById("btn-refresh").addEventListener("click", refreshAll);
document.getElementById("btn-apply-filters").addEventListener("click", () => { state.page = 1; refreshAll(); });
document.getElementById("btn-clear-filters").addEventListener("click", () => {
  ["f-search", "f-category", "f-priority", "f-analysis", "f-label", "f-calendar", "f-from", "f-to"].forEach((id) => {
    document.getElementById(id).value = "";
  });
  state.page = 1;
  refreshAll();
});
document.getElementById("btn-prev").addEventListener("click", () => { if (state.page > 1) { state.page--; refreshAll(); } });
document.getElementById("btn-next").addEventListener("click", () => { if (state.page < state.totalPages) { state.page++; refreshAll(); } });

async function triggerSync(clearHistory = false) {
  const token = getAdminToken();
  if (!token) return;
  const btn = document.getElementById(clearHistory ? "btn-full-sync" : "btn-sync");
  const origText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Syncing...";
  try {
    const url = clearHistory ? "/admin/sync?clear_history=true" : "/admin/sync";
    const res = await fetch(url, { method: "POST", headers: { "x-admin-token": token } });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Sync failed");
    const mode = clearHistory ? "Full sync (history cleared)" : "Sync";
    showAlert(`${mode} completed (Job ${data.job_id}): ${data.processed} new email(s) processed.`, "success");
    await refreshAll();
  } catch (err) {
    showAlert(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = origText;
  }
}

document.getElementById("btn-sync").addEventListener("click", () => triggerSync(false));
document.getElementById("btn-full-sync").addEventListener("click", () => {
  if (confirm("Clear saved Gmail history ID and re-sync all emails from INITIAL_SYNC_DAYS?")) {
    triggerSync(true);
  }
});

refreshAll();
state.refreshTimer = setInterval(refreshAll, 30000);

window.loadTrainingView = async function () {
  const [qRes, dRes, sRes, jRes, mRes] = await Promise.all([
    fetch("/review/queue?limit=10"),
    fetch("/training/datasets/summary"),
    fetch("/training/datasets/snapshots"),
    fetch("/training/jobs"),
    fetch("/models"),
  ]);
  const q = await qRes.json();
  const d = await dRes.json();
  const s = await sRes.json();
  const j = await jRes.json();
  const m = await mRes.json();

  document.getElementById("review-queue-body").innerHTML = (q.items || []).length
    ? `<table class="table table-sm mb-0"><thead><tr><th>Subject</th><th>Pred</th><th>Action</th></tr></thead><tbody>
      ${q.items.map((i) => `<tr><td class="text-truncate" style="max-width:200px;">${esc(i.subject)}</td><td>${esc(i.predicted_category)}</td><td><button class="btn btn-sm btn-outline-success" onclick="acceptPrediction(${i.email_id}, '${esc(i.predicted_category)}', ${i.predicted_priority ?? 1})">Accept</button></td></tr>`).join("")}
      </tbody></table>`
    : `<p class="text-muted small p-3 mb-0">No pending reviews.</p>`;

  document.getElementById("dataset-summary-body").innerHTML = `
    <p class="mb-1"><strong>Approved Examples:</strong> ${d.approved_examples} / ${d.reviewed_examples} reviewed</p>
    <p class="mb-2 small text-muted">Accepted: ${d.accepted_predictions} | Corrected: ${d.corrected_predictions} | Uncertain: ${d.uncertain_examples}</p>
    <h6>Snapshots (${(s.snapshots || []).length})</h6>
    ${(s.snapshots || []).slice(0, 5).map((sn) => `<div class="small border-bottom py-1">#${sn.id} ${esc(sn.name)} — ${sn.manifest?.total_included || 0} examples</div>`).join("") || '<p class="text-muted small mb-0">No snapshots yet.</p>'}
  `;

  document.getElementById("training-jobs-body").innerHTML = (j.jobs || []).length
    ? `<table class="table table-sm mb-0"><thead><tr><th>ID</th><th>Strategy</th><th>Status</th><th>Progress</th></tr></thead><tbody>
      ${j.jobs.slice(0, 5).map((jb) => `<tr><td>#${jb.id}</td><td>${esc(jb.strategy)}</td><td>${statusBadge(jb.status)}</td><td>${Math.round((jb.progress || 0) * 100)}%</td></tr>`).join("")}
      </tbody></table>`
    : `<p class="text-muted small p-3 mb-0">No training jobs yet.</p>`;

  document.getElementById("model-registry-body").innerHTML = (m.models || []).length
    ? `<table class="table table-sm mb-0"><thead><tr><th>Name</th><th>Status</th><th>Macro-F1</th><th>Actions</th></tr></thead><tbody>
      ${m.models.slice(0, 5).map((mv) => `<tr>
        <td class="small">${esc(mv.name)}</td>
        <td>${statusBadge(mv.status)}</td>
        <td>${mv.evaluation?.macro_f1 ?? "—"}</td>
        <td>
          ${mv.status === "CANDIDATE" ? `<button class="btn btn-sm btn-outline-primary" onclick="approveModel(${mv.id})">Approve</button>` : ""}
          ${mv.status === "APPROVED" ? `<button class="btn btn-sm btn-success" onclick="deployModel(${mv.id})">Deploy</button>` : ""}
          ${mv.status === "RETIRED" ? `<button class="btn btn-sm btn-outline-warning" onclick="rollbackModel(${mv.id})">Rollback</button>` : ""}
        </td>
      </tr>`).join("")}
      </tbody></table>`
    : `<p class="text-muted small p-3 mb-0">No candidate models yet.</p>`;
};

window.acceptPrediction = async function (emailId, category, priority) {
  const token = getAdminToken();
  if (!token) return;
  const res = await fetch(`/emails/${emailId}/feedback/review`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "x-admin-token": token },
    body: JSON.stringify({ target: { category, priority }, source: "ACCEPTED", review_status: "APPROVED" }),
  });
  if (!res.ok) return showAlert("Failed to save feedback");
  showAlert("Prediction accepted & approved for dataset.", "success");
  loadTrainingView();
};

window.createSnapshotPrompt = async function () {
  const token = getAdminToken();
  if (!token) return;
  const name = prompt("Snapshot name:", `snap-${new Date().toISOString().slice(0, 10)}`);
  if (!name) return;
  const res = await fetch("/training/datasets/snapshots", {
    method: "POST",
    headers: { "Content-Type": "application/json", "x-admin-token": token },
    body: JSON.stringify({ name }),
  });
  const data = await res.json();
  if (!res.ok) return showAlert(data.detail || "Snapshot failed");
  showAlert(`Snapshot #${data.id} created.`, "success");
  loadTrainingView();
};

window.startTrainingPrompt = async function () {
  const token = getAdminToken();
  if (!token) return;
  const snapId = prompt("Enter Snapshot ID to train CLASSIFIER on:");
  if (!snapId) return;
  const res = await fetch("/training/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json", "x-admin-token": token },
    body: JSON.stringify({ snapshot_id: Number(snapId), strategy: "CLASSIFIER" }),
  });
  const data = await res.json();
  if (!res.ok) return showAlert(data.detail || "Failed to start job");
  showAlert(`Training job #${data.job_id} started.`, "success");
  loadTrainingView();
};

window.approveModel = async function (id) {
  const token = getAdminToken();
  if (!token) return;
  const res = await fetch(`/models/${id}/approve`, { method: "POST", headers: { "x-admin-token": token } });
  if (!res.ok) return showAlert("Approve failed");
  loadTrainingView();
};

window.deployModel = async function (id) {
  const token = getAdminToken();
  if (!token) return;
  const res = await fetch(`/models/${id}/deploy`, { method: "POST", headers: { "x-admin-token": token } });
  if (!res.ok) return showAlert("Deploy failed");
  loadTrainingView();
};

window.rollbackModel = async function (id) {
  const token = getAdminToken();
  if (!token) return;
  const res = await fetch(`/models/${id}/rollback`, { method: "POST", headers: { "x-admin-token": token } });
  if (!res.ok) return showAlert("Rollback failed");
  loadTrainingView();
};
