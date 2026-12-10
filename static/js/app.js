/* ==========================================================================
   SaccoPay — front-end helpers (vanilla JS)
   ========================================================================== */
(function () {
  "use strict";

  /* ---------- CSRF helper (reads Django cookie) ---------- */
  function getCookie(name) {
    const parts = document.cookie ? document.cookie.split(";") : [];
    for (let i = 0; i < parts.length; i++) {
      const c = parts[i].trim();
      if (c.startsWith(name + "=")) {
        return decodeURIComponent(c.substring(name.length + 1));
      }
    }
    return null;
  }

  function csrfToken() {
    return getCookie("csrftoken") || "";
  }

  /* ---------- Toast ---------- */
  function toastStack() {
    let stack = document.querySelector(".toast-stack");
    if (!stack) {
      stack = document.createElement("div");
      stack.className = "toast-stack";
      document.body.appendChild(stack);
    }
    return stack;
  }

  function toast(message, type, timeout) {
    type = type || "info";
    timeout = timeout || 3500;
    const el = document.createElement("div");
    el.className = "toast toast-" + type;
    el.setAttribute("role", "status");
    el.textContent = message;
    toastStack().appendChild(el);
    setTimeout(function () {
      el.style.transition = "opacity .15s ease, transform .15s ease";
      el.style.opacity = "0";
      el.style.transform = "translateY(6px)";
      setTimeout(function () { el.remove(); }, 200);
    }, timeout);
  }

  /* ---------- Modal ---------- */
  function openModal(id) {
    const m = document.getElementById(id);
    if (!m) return;
    m.classList.add("is-open");
    m.setAttribute("aria-hidden", "false");
    const firstInput = m.querySelector("input, select, textarea, button");
    if (firstInput) firstInput.focus();
  }

  function closeModal(id) {
    const m = document.getElementById(id);
    if (!m) return;
    m.classList.remove("is-open");
    m.setAttribute("aria-hidden", "true");
  }

  /* ---------- Skeleton helpers ---------- */
  function showSkeleton(container) {
    if (!container) return;
    container.setAttribute("data-loading", "1");
    const sk = container.querySelector("[data-skeleton]");
    if (sk) sk.classList.remove("hidden");
    const real = container.querySelector("[data-real]");
    if (real) real.classList.add("hidden");
  }

  function hideSkeleton(container) {
    if (!container) return;
    container.removeAttribute("data-loading");
    const sk = container.querySelector("[data-skeleton]");
    if (sk) sk.classList.add("hidden");
    const real = container.querySelector("[data-real]");
    if (real) real.classList.remove("hidden");
  }

  /* ---------- Fetch wrapper with CSRF + JSON ---------- */
  async function apiFetch(url, options) {
    options = options || {};
    const headers = Object.assign(
      { "Accept": "application/json" },
      options.headers || {}
    );
    if (options.body && typeof options.body !== "string") {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(options.body);
    }
    const method = (options.method || "GET").toUpperCase();
    if (method !== "GET" && method !== "HEAD") {
      headers["X-CSRFToken"] = csrfToken();
    }
    const res = await fetch(url, Object.assign({}, options, { headers: headers }));
    let data = null;
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      data = await res.json().catch(function () { return null; });
    }
    return { ok: res.ok, status: res.status, data: data, response: res };
  }

  /* ---------- Delegated event wiring ---------- */
  document.addEventListener("click", function (e) {
    const openBtn = e.target.closest("[data-modal-open]");
    if (openBtn) {
      e.preventDefault();
      openModal(openBtn.getAttribute("data-modal-open"));
      return;
    }
    const closeBtn = e.target.closest("[data-modal-close]");
    if (closeBtn) {
      e.preventDefault();
      closeModal(closeBtn.getAttribute("data-modal-close"));
      return;
    }
    /* clicking backdrop closes modal */
    if (e.target.classList && e.target.classList.contains("modal-backdrop")) {
      const id = e.target.id;
      if (id) closeModal(id);
    }
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      document.querySelectorAll(".modal-backdrop.is-open").forEach(function (m) {
        closeModal(m.id);
      });
    }
  });

  /* ---------- Auto-dismiss Django messages as toasts ---------- */
  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-toast]").forEach(function (el) {
      toast(el.getAttribute("data-toast"), el.getAttribute("data-toast-type") || "info");
      el.remove();
    });
  });

  /* ---------- Auto-format money as user types (data-money input) ---------- */
  document.addEventListener("input", function (e) {
    const el = e.target;
    if (!el.matches || !el.matches("input[data-money]")) return;
    const digits = el.value.replace(/[^\d]/g, "");
    el.value = digits ? Number(digits).toLocaleString("en-UG") : "";
  });

  /* ---------- Expose globals ---------- */
  window.SaccoPay = {
    toast: toast,
    openModal: openModal,
    closeModal: closeModal,
    showSkeleton: showSkeleton,
    hideSkeleton: hideSkeleton,
    apiFetch: apiFetch,
    csrfToken: csrfToken,
  };
})();