"use strict";

const state = {
  user: null,
  meta: null,
  myClaims: [],
  employees: [],
  activeTab: "my-claims",
};

function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function money(val) {
  return `$${Number(val || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function todayIso() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function showToast(message, type = "info") {
  const box = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

async function api(url, options = {}) {
  const opts = {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  };
  const res = await fetch(url, opts);
  const contentType = res.headers.get("Content-Type") || "";
  if (contentType.includes("application/json")) {
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    return data;
  }
  if (!res.ok) {
    throw new Error(`Request failed (${res.status})`);
  }
  return res;
}

function renderReceiptCell(path) {
  if (!path) return `<span class="muted">None</span>`;
  if (path.startsWith("uploads/receipts/")) {
    const safeHref = "/" + encodeURI(path);
    const label = path.split("/").pop();
    return `<a href="${escapeHtml(safeHref)}" target="_blank" rel="noopener">${escapeHtml(label)}</a>`;
  }
  return `<code>${escapeHtml(path)}</code>`;
}

function setLoggedInUI(user) {
  state.user = user;
  document.getElementById("login-view").classList.add("hidden");
  document.getElementById("app-view").classList.remove("hidden");

  document.getElementById("user-badge").innerHTML = `
    <strong>${escapeHtml(user.name)}</strong>
    <span>(${escapeHtml(user.employee_id)} · ${escapeHtml(user.department)})</span>
    <span class="role-pill">${escapeHtml(user.role)}</span>
  `;

  document.getElementById("tab-approval").classList.toggle("hidden", user.role !== "manager");
  document.getElementById("tab-payment").classList.toggle("hidden", user.role !== "finance");
  document.getElementById("tab-team").classList.toggle("hidden", user.role === "employee");

  const empFilterWrap = document.getElementById("filter-emp-wrap");
  const deptFilterWrap = document.getElementById("filter-dept-wrap");
  empFilterWrap.classList.toggle("hidden", user.role === "employee");
  deptFilterWrap.classList.toggle("hidden", user.role === "employee");
}

function switchAuthTab(tabName) {
  document.querySelectorAll(".auth-tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.authTab === tabName);
  });
  document.getElementById("auth-panel-login").classList.toggle("hidden", tabName !== "login");
  document.getElementById("auth-panel-signup").classList.toggle("hidden", tabName !== "signup");
}

async function completeAuthSession(user, message) {
  setLoggedInUI(user);
  await loadMetaAndEmployees();
  resetClaimForm();
  switchTab("my-claims");
  showToast(message, "success");
}

function setLoggedOutUI() {
  state.user = null;
  document.getElementById("app-view").classList.add("hidden");
  document.getElementById("login-view").classList.remove("hidden");
  document.getElementById("signup-form").reset();
  switchAuthTab("login");
}

function switchTab(tabName) {
  state.activeTab = tabName;
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("hidden", panel.id !== `panel-${tabName}`);
  });

  if (tabName === "my-claims") loadMyClaims();
  if (tabName === "approval-queue") loadApprovalQueue();
  if (tabName === "payment-queue") loadPaymentQueue();
  if (tabName === "reports") loadReports();
  if (tabName === "team") loadTeamAndLimits();
}

async function loadMetaAndEmployees() {
  const [meta, empData] = await Promise.all([api("/api/meta"), api("/api/employees")]);
  state.meta = meta;
  state.employees = empData.employees;

  const claimCat = document.getElementById("claim-category");
  claimCat.innerHTML = meta.categories
    .map((c) => `<option value="${escapeHtml(c.category)}">${escapeHtml(c.category)} (Limit: ${money(c.monthly_limit)}/mo)</option>`)
    .join("");

  const claimMethod = document.getElementById("claim-method");
  claimMethod.innerHTML = meta.payment_methods
    .map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`)
    .join("");

  const filterCat = document.getElementById("filter-category");
  filterCat.innerHTML =
    `<option value="">All Categories</option>` +
    meta.categories.map((c) => `<option value="${escapeHtml(c.category)}">${escapeHtml(c.category)}</option>`).join("");

  const filterStatus = document.getElementById("filter-status");
  filterStatus.innerHTML =
    `<option value="">All Statuses</option>` +
    meta.statuses.map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join("");

  const filterDept = document.getElementById("filter-department");
  filterDept.innerHTML =
    `<option value="">All Departments</option>` +
    meta.departments.map((d) => `<option value="${escapeHtml(d)}">${escapeHtml(d)}</option>`).join("");

  const filterEmp = document.getElementById("filter-employee");
  filterEmp.innerHTML =
    `<option value="">All Employees</option>` +
    state.employees
      .map((e) => `<option value="${escapeHtml(e.id)}">${escapeHtml(e.employee_id)} — ${escapeHtml(e.name)}</option>`)
      .join("");
}

function resetClaimForm() {
  document.getElementById("claim-edit-id").value = "";
  document.getElementById("claim-form-title").textContent = "Submit Expense Claim";
  document.getElementById("reset-claim-btn").classList.add("hidden");
  document.getElementById("claim-date").value = todayIso();
  document.getElementById("claim-date").max = todayIso();
  document.getElementById("claim-amount").value = "";
  document.getElementById("claim-description").value = "";
  document.getElementById("claim-receipt").value = "";
  document.getElementById("limit-warning-box").classList.add("hidden");
}

function renderMyLimits(claims) {
  if (!state.meta) return;
  const currentMonth = todayIso().slice(0, 7);
  const spendByCat = {};
  for (const c of claims) {
    if (c.status !== "Rejected" && c.expense_date.startsWith(currentMonth)) {
      spendByCat[c.category] = (spendByCat[c.category] || 0) + Number(c.amount);
    }
  }
  const container = document.getElementById("my-limits-summary");
  container.innerHTML = state.meta.categories
    .map((cat) => {
      const used = spendByCat[cat.category] || 0;
      const pct = Math.min(100, Math.round((used / cat.monthly_limit) * 100));
      const over = used > cat.monthly_limit;
      return `
        <div class="limit-item">
          <div class="limit-row">
            <strong>${escapeHtml(cat.category)} (${currentMonth})</strong>
            <span>${money(used)} / ${money(cat.monthly_limit)}</span>
          </div>
          <div class="limit-bar">
            <div class="limit-fill ${over ? "over" : ""}" style="width: ${pct}%"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

async function checkLiveLimit() {
  const amount = Number(document.getElementById("claim-amount").value);
  const expenseDate = document.getElementById("claim-date").value;
  const category = document.getElementById("claim-category").value;
  const editId = document.getElementById("claim-edit-id").value;
  const box = document.getElementById("limit-warning-box");

  if (!amount || amount <= 0 || !expenseDate || !category) {
    box.classList.add("hidden");
    return;
  }
  try {
    const res = await api("/api/limits/check", {
      method: "POST",
      body: JSON.stringify({
        amount,
        expense_date: expenseDate,
        category,
        exclude_claim_id: editId || null,
      }),
    });
    if (res.exceeded && res.warning) {
      box.textContent = `Warning: ${res.warning}`;
      box.classList.remove("hidden");
    } else {
      box.classList.add("hidden");
    }
  } catch {
    box.classList.add("hidden");
  }
}

async function loadMyClaims() {
  const data = await api("/api/claims");
  state.myClaims = data.claims;
  renderMyLimits(state.myClaims);

  const tbody = document.getElementById("my-claims-tbody");
  if (!state.myClaims.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="muted">No claims submitted yet.</td></tr>`;
    return;
  }

  tbody.innerHTML = state.myClaims
    .map((c) => {
      const warn = c.limit_warning ? `<div class="warn-pill">${escapeHtml(c.limit_warning)}</div>` : "";
      const draftActions =
        c.status === "Draft"
          ? `<button class="btn secondary sm" data-edit="${c.id}">Edit</button>
             <button class="btn primary sm" data-submit="${c.id}">Submit</button>`
          : "";
      return `
        <tr>
          <td><strong>${escapeHtml(c.claim_number)}</strong></td>
          <td>${escapeHtml(c.expense_date)}</td>
          <td>${escapeHtml(c.category)}</td>
          <td>${escapeHtml(c.description)}${warn}</td>
          <td class="num">${money(c.amount)}</td>
          <td>${renderReceiptCell(c.receipt_path)}</td>
          <td><span class="badge status-${escapeHtml(c.status)}">${escapeHtml(c.status)}</span></td>
          <td>
            <div class="btn-group">
              ${draftActions}
              <button class="btn ghost sm" data-detail="${c.id}">Details &amp; Audit</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
}

async function submitClaimForm(submitFlag) {
  const editId = document.getElementById("claim-edit-id").value;
  const payload = {
    expense_date: document.getElementById("claim-date").value,
    category: document.getElementById("claim-category").value,
    amount: document.getElementById("claim-amount").value,
    payment_method: document.getElementById("claim-method").value,
    description: document.getElementById("claim-description").value,
    receipt_path: document.getElementById("claim-receipt").value,
    submit: submitFlag,
  };

  try {
    const res = editId
      ? await api(`/api/claims/${editId}`, { method: "PUT", body: JSON.stringify(payload) })
      : await api("/api/claims", { method: "POST", body: JSON.stringify(payload) });

    if (res.claim.limit_warning) {
      showToast(`Saved with limit warning: ${res.claim.limit_warning}`, "info");
    } else {
      showToast(submitFlag ? "Claim submitted for approval." : "Draft saved.", "success");
    }
    resetClaimForm();
    await loadMyClaims();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function loadApprovalQueue() {
  const data = await api("/api/queues/approval");
  const tbody = document.getElementById("approval-tbody");
  if (!data.claims.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="muted">No submitted claims waiting for approval.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.claims
    .map((c) => {
      const warn = c.limit_warning ? `<div class="warn-pill">${escapeHtml(c.limit_warning)}</div>` : "";
      const decisionControls = c.can_decide
        ? `<div class="inline-action-box">
             <input type="text" placeholder="Mandatory decision note..." id="note-${c.id}" />
             <div class="inline-action-btns">
               <button class="btn success sm" data-decide="Approved" data-id="${c.id}">Approve</button>
               <button class="btn danger sm" data-decide="Rejected" data-id="${c.id}">Reject</button>
               <button class="btn ghost sm" data-detail="${c.id}">Audit</button>
             </div>
           </div>`
        : `<div class="inline-action-box">
             <span class="warn-pill">Own Claim — Self-Approval Blocked</span>
             <button class="btn ghost sm" data-detail="${c.id}">View Details</button>
           </div>`;
      return `
        <tr>
          <td><strong>${escapeHtml(c.claim_number)}</strong></td>
          <td>${escapeHtml(c.employee_name)} (${escapeHtml(c.employee_code)})</td>
          <td>${escapeHtml(c.department)}</td>
          <td>${escapeHtml(c.expense_date)}</td>
          <td>${escapeHtml(c.category)}</td>
          <td>${escapeHtml(c.description)}${warn}</td>
          <td class="num">${money(c.amount)}</td>
          <td>${renderReceiptCell(c.receipt_path)}</td>
          <td>${decisionControls}</td>
        </tr>
      `;
    })
    .join("");
}

async function loadPaymentQueue() {
  const data = await api("/api/queues/payment");
  const tbody = document.getElementById("payment-tbody");
  if (!data.claims.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="muted">No approved claims awaiting reimbursement.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.claims
    .map((c) => {
      return `
        <tr>
          <td><strong>${escapeHtml(c.claim_number)}</strong></td>
          <td>${escapeHtml(c.employee_name)} (${escapeHtml(c.employee_code)})</td>
          <td>${escapeHtml(c.department)}</td>
          <td>${escapeHtml(c.expense_date)}</td>
          <td>${escapeHtml(c.category)}</td>
          <td class="num">${money(c.amount)}</td>
          <td>${escapeHtml(c.decided_by_name || "-")}<div class="muted">${escapeHtml(c.decision_note || "")}</div></td>
          <td>
            <div class="inline-action-box">
              <input type="date" id="pay-date-${c.id}" value="${todayIso()}" max="${todayIso()}" />
              <input type="text" id="pay-ref-${c.id}" placeholder="Payment reference (e.g. ACH-2026-881)" />
              <div class="inline-action-btns">
                <button class="btn primary sm" data-pay="${c.id}">Mark Paid</button>
                <button class="btn ghost sm" data-detail="${c.id}">Audit</button>
              </div>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
}

function getReportQueryParams() {
  const params = new URLSearchParams();
  const map = {
    employee_id: document.getElementById("filter-employee").value,
    department: document.getElementById("filter-department").value,
    category: document.getElementById("filter-category").value,
    status: document.getElementById("filter-status").value,
    start_date: document.getElementById("filter-start").value,
    end_date: document.getElementById("filter-end").value,
  };
  for (const [k, v] of Object.entries(map)) {
    if (v) params.set(k, v);
  }
  return params;
}

async function loadReports() {
  const params = getReportQueryParams();
  const data = await api(`/api/reports?${params.toString()}`);
  const sum = data.summary;

  const cards = [
    { label: `Total (${sum.total_count})`, val: money(sum.total_amount) },
    ...Object.entries(sum.by_status).map(([st, bucket]) => ({
      label: `${st} (${bucket.count})`,
      val: money(bucket.amount),
    })),
  ];
  document.getElementById("report-summary-cards").innerHTML = cards
    .map(
      (c) => `
      <div class="sum-card">
        <div class="sum-label">${escapeHtml(c.label)}</div>
        <div class="sum-value">${escapeHtml(c.val)}</div>
      </div>`
    )
    .join("");

  const tbody = document.getElementById("reports-tbody");
  if (!data.claims.length) {
    tbody.innerHTML = `<tr><td colspan="10" class="muted">No claims match the selected filters.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.claims
    .map((c) => {
      const payInfo = c.payment_reference ? `${c.payment_date} (${c.payment_reference})` : "-";
      return `
        <tr>
          <td><strong>${escapeHtml(c.claim_number)}</strong></td>
          <td>${escapeHtml(c.employee_name)} (${escapeHtml(c.employee_code)})</td>
          <td>${escapeHtml(c.department)}</td>
          <td>${escapeHtml(c.expense_date)}</td>
          <td>${escapeHtml(c.category)}</td>
          <td>${escapeHtml(c.description)}</td>
          <td class="num">${money(c.amount)}</td>
          <td><span class="badge status-${escapeHtml(c.status)}">${escapeHtml(c.status)}</span></td>
          <td>${escapeHtml(payInfo)}</td>
          <td><button class="btn ghost sm" data-detail="${c.id}">View</button></td>
        </tr>
      `;
    })
    .join("");
}

async function loadTeamAndLimits() {
  const [empData, limitsData] = await Promise.all([api("/api/employees"), api("/api/limits")]);
  state.employees = empData.employees;

  document.getElementById("employee-count-badge").textContent = `${state.employees.length} Active Staff`;
  document.getElementById("employees-tbody").innerHTML = state.employees
    .map(
      (e) => `
      <tr>
        <td><strong>${escapeHtml(e.employee_id)}</strong></td>
        <td>${escapeHtml(e.name)}</td>
        <td>${escapeHtml(e.department)}</td>
        <td>${escapeHtml(e.email)}</td>
        <td><span class="role-pill">${escapeHtml(e.role)}</span></td>
      </tr>`
    )
    .join("");

  const canEditLimits = state.user && state.user.role === "finance";
  document.getElementById("limits-admin-list").innerHTML = limitsData.limits
    .map(
      (lim) => `
      <div class="limit-item">
        <div class="limit-row">
          <strong>${escapeHtml(lim.category)}</strong>
          ${
            canEditLimits
              ? `<div class="btn-group">
                   <input type="number" step="0.01" min="1" id="lim-input-${escapeHtml(lim.category)}" value="${lim.monthly_limit}" style="width:120px" />
                   <button class="btn secondary sm" data-save-limit="${escapeHtml(lim.category)}">Update</button>
                 </div>`
              : `<span>${money(lim.monthly_limit)} / month</span>`
          }
        </div>
      </div>`
    )
    .join("");
}

async function openClaimDetail(claimId) {
  try {
    const data = await api(`/api/claims/${claimId}`);
    const c = data.claim;
    document.getElementById("modal-title").textContent = `${c.claim_number} — ${c.status}`;

    const auditRows = (c.audit_history || [])
      .map(
        (a) => `
        <tr>
          <td>${escapeHtml(a.created_at)}</td>
          <td>${escapeHtml(a.actor_name)} (${escapeHtml(a.actor_role)})</td>
          <td><strong>${escapeHtml(a.action)}</strong></td>
          <td>${escapeHtml(a.from_status || "-")} → ${escapeHtml(a.to_status)}</td>
          <td>${escapeHtml(a.note || "-")}</td>
        </tr>`
      )
      .join("");

    document.getElementById("modal-body").innerHTML = `
      <div class="detail-grid">
        <div class="detail-item"><strong>Employee</strong>${escapeHtml(c.employee_name)} (${escapeHtml(c.employee_code)})</div>
        <div class="detail-item"><strong>Department</strong>${escapeHtml(c.department)}</div>
        <div class="detail-item"><strong>Expense Date</strong>${escapeHtml(c.expense_date)}</div>
        <div class="detail-item"><strong>Category</strong>${escapeHtml(c.category)}</div>
        <div class="detail-item"><strong>Amount</strong>${money(c.amount)}</div>
        <div class="detail-item"><strong>Payment Method</strong>${escapeHtml(c.payment_method)}</div>
        <div class="detail-item"><strong>Receipt</strong>${renderReceiptCell(c.receipt_path)}</div>
        <div class="detail-item"><strong>Manager Decision</strong>${escapeHtml(c.decided_by_name || "-")} ${c.decision_note ? `: ${escapeHtml(c.decision_note)}` : ""}</div>
        <div class="detail-item"><strong>Reimbursement</strong>${c.payment_reference ? `${escapeHtml(c.payment_date)} · ${escapeHtml(c.payment_reference)}` : "-"}</div>
      </div>
      ${c.limit_warning ? `<div class="alert warn" style="margin-bottom:14px">${escapeHtml(c.limit_warning)}</div>` : ""}
      <p><strong>Description:</strong> ${escapeHtml(c.description)}</p>
      <h4>Audit Trail</h4>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Timestamp (UTC)</th>
              <th>Actor</th>
              <th>Action</th>
              <th>Transition</th>
              <th>Note</th>
            </tr>
          </thead>
          <tbody>${auditRows}</tbody>
        </table>
      </div>
    `;
    document.getElementById("detail-modal").classList.remove("hidden");
  } catch (err) {
    showToast(err.message, "error");
  }
}

function wireEvents() {
  document.querySelectorAll(".auth-tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchAuthTab(btn.dataset.authTab));
  });
  document.getElementById("go-signup-btn").addEventListener("click", () => switchAuthTab("signup"));
  document.getElementById("go-login-btn").addEventListener("click", () => switchAuthTab("login"));

  document.querySelectorAll(".demo-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("login-email").value = btn.dataset.email;
      document.getElementById("login-password").value = btn.dataset.pass;
    });
  });

  document.getElementById("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const email = document.getElementById("login-email").value;
      const password = document.getElementById("login-password").value;
      const res = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      await completeAuthSession(res.user, `Signed in as ${res.user.name}`);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("signup-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const password = document.getElementById("signup-password").value;
    const confirm = document.getElementById("signup-confirm").value;
    if (password !== confirm) {
      showToast("Passwords do not match.", "error");
      return;
    }
    try {
      const res = await api("/api/auth/signup", {
        method: "POST",
        body: JSON.stringify({
          employee_id: document.getElementById("signup-emp-id").value,
          name: document.getElementById("signup-name").value,
          department: document.getElementById("signup-dept").value,
          email: document.getElementById("signup-email").value,
          password,
        }),
      });
      e.target.reset();
      await completeAuthSession(res.user, `Welcome, ${res.user.name}! Your account is ready.`);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("logout-btn").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST", body: "{}" });
    setLoggedOutUI();
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.getElementById("claim-form").addEventListener("submit", (e) => {
    e.preventDefault();
    submitClaimForm(true);
  });

  document.getElementById("save-draft-btn").addEventListener("click", () => submitClaimForm(false));
  document.getElementById("reset-claim-btn").addEventListener("click", resetClaimForm);

  ["claim-amount", "claim-date", "claim-category"].forEach((id) => {
    document.getElementById(id).addEventListener("change", checkLiveLimit);
    document.getElementById(id).addEventListener("input", checkLiveLimit);
  });

  document.getElementById("receipt-file-input").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const res = await api("/api/upload-receipt", {
          method: "POST",
          body: JSON.stringify({ filename: file.name, content_base64: reader.result }),
        });
        document.getElementById("claim-receipt").value = res.receipt_path;
        showToast(`Uploaded ${res.filename}`, "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    };
    reader.readAsDataURL(file);
  });

  document.getElementById("my-claims-tbody").addEventListener("click", async (e) => {
    const editId = e.target.dataset.edit;
    const submitId = e.target.dataset.submit;
    const detailId = e.target.dataset.detail;
    if (editId) {
      const claim = state.myClaims.find((c) => String(c.id) === editId);
      if (!claim) return;
      document.getElementById("claim-edit-id").value = claim.id;
      document.getElementById("claim-form-title").textContent = `Edit Draft ${claim.claim_number}`;
      document.getElementById("reset-claim-btn").classList.remove("hidden");
      document.getElementById("claim-date").value = claim.expense_date;
      document.getElementById("claim-category").value = claim.category;
      document.getElementById("claim-amount").value = claim.amount;
      document.getElementById("claim-method").value = claim.payment_method;
      document.getElementById("claim-description").value = claim.description;
      document.getElementById("claim-receipt").value = claim.receipt_path;
      checkLiveLimit();
      window.scrollTo({ top: 0, behavior: "smooth" });
    } else if (submitId) {
      try {
        await api(`/api/claims/${submitId}/submit`, { method: "POST", body: "{}" });
        showToast("Draft submitted for manager approval.", "success");
        await loadMyClaims();
      } catch (err) {
        showToast(err.message, "error");
      }
    } else if (detailId) {
      openClaimDetail(detailId);
    }
  });

  document.getElementById("refresh-approval-btn").addEventListener("click", loadApprovalQueue);
  document.getElementById("approval-tbody").addEventListener("click", async (e) => {
    const detailId = e.target.dataset.detail;
    if (detailId) {
      openClaimDetail(detailId);
      return;
    }
    const decision = e.target.dataset.decide;
    const id = e.target.dataset.id;
    if (!decision || !id) return;
    const note = (document.getElementById(`note-${id}`).value || "").trim();
    if (!note) {
      showToast("A decision note is mandatory before approving or rejecting.", "error");
      return;
    }
    try {
      await api(`/api/claims/${id}/decide`, {
        method: "POST",
        body: JSON.stringify({ decision, decision_note: note }),
      });
      showToast(`Claim ${decision.toLowerCase()}.`, "success");
      await loadApprovalQueue();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("refresh-payment-btn").addEventListener("click", loadPaymentQueue);
  document.getElementById("payment-tbody").addEventListener("click", async (e) => {
    const detailId = e.target.dataset.detail;
    if (detailId) {
      openClaimDetail(detailId);
      return;
    }
    const id = e.target.dataset.pay;
    if (!id) return;
    const paymentDate = document.getElementById(`pay-date-${id}`).value;
    const paymentRef = (document.getElementById(`pay-ref-${id}`).value || "").trim();
    try {
      await api(`/api/claims/${id}/pay`, {
        method: "POST",
        body: JSON.stringify({ payment_date: paymentDate, payment_reference: paymentRef }),
      });
      showToast("Claim marked as Paid.", "success");
      await loadPaymentQueue();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("report-filter-form").addEventListener("submit", (e) => {
    e.preventDefault();
    loadReports();
  });
  document.getElementById("clear-filters-btn").addEventListener("click", () => {
    ["filter-employee", "filter-department", "filter-category", "filter-status", "filter-start", "filter-end"].forEach(
      (id) => (document.getElementById(id).value = "")
    );
    loadReports();
  });

  document.getElementById("export-csv-btn").addEventListener("click", () => {
    const params = getReportQueryParams();
    window.location.href = `/api/reports/csv?${params.toString()}`;
  });

  document.getElementById("open-printable-btn").addEventListener("click", () => {
    const params = new URLSearchParams();
    const emp = document.getElementById("filter-employee").value;
    const start = document.getElementById("filter-start").value;
    const end = document.getElementById("filter-end").value;
    if (emp) params.set("employee_id", emp);
    if (start) params.set("start_date", start);
    if (end) params.set("end_date", end);
    window.open(`/reports/printable?${params.toString()}`, "_blank");
  });

  document.getElementById("my-printable-btn").addEventListener("click", () => {
    window.open(`/reports/printable`, "_blank");
  });

  document.getElementById("reports-tbody").addEventListener("click", (e) => {
    if (e.target.dataset.detail) openClaimDetail(e.target.dataset.detail);
  });

  document.getElementById("employee-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/employees", {
        method: "POST",
        body: JSON.stringify({
          employee_id: document.getElementById("emp-code").value,
          name: document.getElementById("emp-name").value,
          department: document.getElementById("emp-dept").value,
          email: document.getElementById("emp-email").value,
          role: document.getElementById("emp-role").value,
          password: document.getElementById("emp-password").value,
        }),
      });
      showToast("Employee profile created.", "success");
      e.target.reset();
      document.getElementById("emp-password").value = "Welcome123!";
      await loadMetaAndEmployees();
      await loadTeamAndLimits();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("limits-admin-list").addEventListener("click", async (e) => {
    const cat = e.target.dataset.saveLimit;
    if (!cat) return;
    const val = document.getElementById(`lim-input-${cat}`).value;
    try {
      await api(`/api/limits/${encodeURIComponent(cat)}`, {
        method: "PUT",
        body: JSON.stringify({ monthly_limit: val }),
      });
      showToast(`Updated ${cat} monthly limit.`, "success");
      await loadMetaAndEmployees();
      await loadTeamAndLimits();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("close-modal-btn").addEventListener("click", () => {
    document.getElementById("detail-modal").classList.add("hidden");
  });
  document.getElementById("detail-modal").addEventListener("click", (e) => {
    if (e.target.id === "detail-modal") {
      document.getElementById("detail-modal").classList.add("hidden");
    }
  });
}

async function bootstrap() {
  wireEvents();
  try {
    const res = await api("/api/auth/me");
    setLoggedInUI(res.user);
    await loadMetaAndEmployees();
    resetClaimForm();
    await loadMyClaims();
  } catch {
    setLoggedOutUI();
  }
}

bootstrap();
