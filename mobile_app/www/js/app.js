/* SaccoPay screen controllers. */
(function () {
  "use strict";

  function fmtUGX(n) {
    if (n === null || n === undefined) return "—";
    return "UGX " + Number(n).toLocaleString("en-UG", { maximumFractionDigits: 0 });
  }

  function fmtDate(s) {
    if (!s) return "—";
    const d = new Date(s);
    if (isNaN(d)) return s;
    return d.toLocaleDateString("en-UG", { day: "2-digit", month: "short", year: "numeric" });
  }

  async function ensureAuth() {
    if (!window.SaccoAPI.getAccess()) {
      window.location.href = "index.html";
      throw new Error("Not authenticated");
    }
    try {
      const profile = await window.SaccoAPI.me();
      if (profile.must_change_password) {
        window.location.href = "set-pin.html";
        throw new Error("Must change PIN");
      }
      await window.SaccoDB.setProfile(profile);
      return profile;
    } catch (err) {
      if (err.status === 401) {
        window.SaccoAPI.clearTokens();
        window.location.href = "index.html";
      }
      throw err;
    }
  }

  // ---------------------------------------------------------------------
  // Dashboard
  // ---------------------------------------------------------------------
  async function initDashboard() {
    let profile;
    try {
      profile = await ensureAuth();
    } catch { return; }

    // Render from cache first.
    const cached = window.SaccoDB.getDashboard();
    if (cached) {
      renderDashboard(profile, cached.data);
    }

    try {
      const fresh = await window.SaccoAPI.dashboard();
      await window.SaccoDB.setDashboard(fresh);
      renderDashboard(profile, fresh);
    } catch (err) {
      if (!cached) {
        document.getElementById("balance").textContent = "Offline";
      }
    }
  }

  function renderDashboard(profile, data) {
    document.getElementById("sacco-name").textContent = data.sacco_name || profile.sacco_name || "";
    document.getElementById("member-greeting").textContent =
      "Hi, " + (data.full_name || profile.full_name || "").split(" ")[0];
    document.getElementById("member-number").textContent =
      "Member #" + (data.member_number || profile.member_number || "—");
    document.getElementById("balance").textContent = fmtUGX(data.savings_balance);
    document.getElementById("deposits-this-month").textContent =
      "+ " + fmtUGX(data.deposits_this_month) + " this month";

    // Active loan
    if (data.active_loan_outstanding !== null && data.active_loan_outstanding !== undefined) {
      const block = document.getElementById("active-loan-block");
      block.classList.remove("hidden");
      document.getElementById("loan-outstanding").textContent = fmtUGX(data.active_loan_outstanding);
      document.getElementById("loan-progress").style.width =
        (data.active_loan_progress || 0) + "%";
      document.getElementById("loan-info").textContent =
        (data.active_loan_progress || 0) + "% repaid";
    } else {
      document.getElementById("active-loan-block").classList.add("hidden");
    }

    if (data.pending_loan_count > 0) {
      document.getElementById("pending-loan-block").classList.remove("hidden");
      document.getElementById("pending-loan-info").textContent =
        data.pending_loan_count + " awaiting approval";
    } else {
      document.getElementById("pending-loan-block").classList.add("hidden");
    }

    // Recent transactions
    const txnsEl = document.getElementById("recent-txns");
    if (data.recent_transactions && data.recent_transactions.length) {
      txnsEl.innerHTML = data.recent_transactions.map((t) => `
        <div class="txn-row">
          <div>
            <div class="txn-type">${escapeHtml(t.type_display)}</div>
            <div class="muted small">${fmtDate(t.occurred_on)}</div>
          </div>
          <div class="${t.type === "WITHDRAWAL" ? "txn-neg" : "txn-pos"}">
            ${t.type === "WITHDRAWAL" ? "−" : "+"}${fmtUGX(t.amount)}
          </div>
        </div>
      `).join("");
    } else {
      txnsEl.innerHTML = '<p class="muted small">No activity yet.</p>';
    }

    // Announcements
    const annEl = document.getElementById("announcements");
    if (data.recent_announcements && data.recent_announcements.length) {
      annEl.innerHTML = data.recent_announcements.map((a) => `
        <div class="txn-row">
          <div>
            <div class="txn-type">${a.is_pinned ? "📌 " : ""}${escapeHtml(a.title)}</div>
            <div class="muted small">${escapeHtml((a.body || "").substring(0, 120))}</div>
          </div>
        </div>
      `).join("");
    } else {
      annEl.innerHTML = '<p class="muted small">No announcements.</p>';
    }
  }

  // ---------------------------------------------------------------------
  // Savings
  // ---------------------------------------------------------------------
  async function initSavings() {
    let profile;
    try { profile = await ensureAuth(); } catch { return; }
    document.getElementById("sacco-name").textContent = profile.sacco_name || "";

    const cached = window.SaccoDB.getTransactions();
    if (cached) {
      document.getElementById("balance").textContent = fmtUGX(cached.data.balance_hint || "—");
      renderTransactions(cached.data.results || []);
    }

    try {
      const data = await window.SaccoAPI.transactions();
      await window.SaccoDB.setTransactions({ results: data.results, balance_hint: null });
      document.getElementById("balance").textContent = "—";  // API doesn't include balance; use dashboard for that
      renderTransactions(data.results || []);
    } catch {}
  }

  function renderTransactions(txns) {
    const el = document.getElementById("txn-list");
    if (!txns.length) {
      el.innerHTML = '<p class="muted small">No transactions yet.</p>';
      return;
    }
    el.innerHTML = txns.map((t) => `
      <div class="txn-row">
        <div>
          <div class="txn-type">${escapeHtml(t.type_display)}${t.is_reversal ? ' <span class="badge badge-yellow">REV</span>' : ""}</div>
          <div class="muted small">${fmtDate(t.occurred_on)} · ${escapeHtml(t.method_display)}</div>
        </div>
        <div class="${t.type === "WITHDRAWAL" ? "txn-neg" : "txn-pos"}">
          ${t.type === "WITHDRAWAL" ? "−" : "+"}${fmtUGX(t.amount)}
        </div>
      </div>
    `).join("");
  }

  // ---------------------------------------------------------------------
  // Loans
  // ---------------------------------------------------------------------
  async function initLoans() {
    let profile;
    try { profile = await ensureAuth(); } catch { return; }
    document.getElementById("sacco-name").textContent = profile.sacco_name || "";

    const cached = window.SaccoDB.getLoans();
    if (cached) renderLoans(cached.data.results || []);

    try {
      const data = await window.SaccoAPI.loans();
      await window.SaccoDB.setLoans({ results: data.results });
      renderLoans(data.results || []);
    } catch {}
  }

  function renderLoans(loans) {
    const el = document.getElementById("loan-list");
    if (!loans.length) {
      el.innerHTML = `
        <div class="card">
          <p class="muted small" style="text-align:center;padding:24px 0;">
            No loans yet. Contact your SACCO to apply.
          </p>
        </div>`;
      return;
    }
    el.innerHTML = loans.map((l) => `
      <div class="card">
        <div class="row-between">
          <strong>${escapeHtml(l.loan_number)}</strong>
          <span class="badge ${l.status === "ACTIVE" ? "badge-green" :
                            l.status === "PAID" ? "badge-blue" :
                            l.status === "REJECTED" ? "badge-red" : "badge-yellow"}">
            ${escapeHtml(l.status_display)}
          </span>
        </div>
        <div class="muted small">Principal ${fmtUGX(l.principal)} · ${l.interest_rate}% interest</div>
        <div class="amount-sm">${fmtUGX(l.outstanding_balance)}</div>
        <div class="muted small">of ${fmtUGX(l.total_payable)} · ${l.repayment_progress_pct}% repaid</div>
        ${l.status === "ACTIVE" ? `
          <div class="progress-bar"><div class="progress-fill" style="width:${l.repayment_progress_pct}%"></div></div>
          <div class="muted small" style="margin-top:6px;">
            ${l.is_overdue ? `<strong style="color:var(--red-500)">Overdue ${l.days_overdue} days</strong>` : `Due ${fmtDate(l.due_date)}`}
          </div>
        ` : ""}
        ${l.status === "REJECTED" && l.rejection_reason ? `<div class="alert alert-warn small" style="margin-top:8px;">${escapeHtml(l.rejection_reason)}</div>` : ""}
      </div>
    `).join("");
  }

  // ---------------------------------------------------------------------
  // Profile
  // ---------------------------------------------------------------------
  async function initProfile() {
    let profile;
    try { profile = await ensureAuth(); } catch { return; }

    document.getElementById("full-name").textContent = profile.full_name || "—";
    document.getElementById("phone").textContent = profile.phone_number || "";
    document.getElementById("member-number").textContent = profile.member_number || "—";
    document.getElementById("sacco-name").textContent = profile.sacco_name || "—";
    document.getElementById("sacco-code").textContent = profile.sacco_code || "—";
    document.getElementById("joined").textContent = fmtDate(profile.date_joined);
    document.getElementById("support-line").textContent =
      profile.support_phone ? ("📞 " + profile.support_phone) : "Contact your SACCO support.";

    document.getElementById("logout-btn").addEventListener("click", async () => {
      if (!confirm("Sign out?")) return;
      await window.SaccoAuth.logout();
      window.location.href = "index.html";
    });
  }

  // ---------------------------------------------------------------------
  function escapeHtml(s) {
    if (s === null || s === undefined) return "";
    return String(s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  window.SaccoApp = { initDashboard, initSavings, initLoans, initProfile };
})();