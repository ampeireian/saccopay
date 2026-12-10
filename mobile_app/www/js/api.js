/* SaccoPay API client — fetch wrapper, JWT refresh, 403 lockout handling. */
(function () {
  "use strict";

  // Base URL — points at your Django server.
  // Local dev with Android emulator:  http://10.0.2.2:8000
  // Deployed:  https://saccopay.onrender.com  (or your custom domain)
  const API_BASE =
    window.localStorage.getItem("api_base") || "http://10.0.2.2:8000";

  const KEYS = {
    access: "saccopay_access",
    refresh: "saccopay_refresh",
  };

  function getAccess() {
    return window.localStorage.getItem(KEYS.access);
  }
  function getRefresh() {
    return window.localStorage.getItem(KEYS.refresh);
  }
  function setTokens(access, refresh) {
    if (access) window.localStorage.setItem(KEYS.access, access);
    if (refresh) window.localStorage.setItem(KEYS.refresh, refresh);
  }
  function clearTokens() {
    window.localStorage.removeItem(KEYS.access);
    window.localStorage.removeItem(KEYS.refresh);
  }

  async function refreshAccess() {
    const refresh = getRefresh();
    if (!refresh) return null;
    try {
      const resp = await fetch(API_BASE + "/api/v1/token/refresh/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh }),
      });
      if (!resp.ok) {
        clearTokens();
        return null;
      }
      const data = await resp.json();
      setTokens(data.access, data.refresh || refresh);
      return data.access;
    } catch {
      return null;
    }
  }

  async function request(path, options) {
    options = options || {};
    const url = API_BASE + path;
    const headers = Object.assign({ Accept: "application/json" }, options.headers || {});
    if (options.body && typeof options.body !== "string") {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(options.body);
    }

    let access = getAccess();
    if (access) headers["Authorization"] = "Bearer " + access;

    let resp = await fetch(url, { ...options, headers });

    // 401 → try refresh once, then retry.
    if (resp.status === 401 && getRefresh()) {
      const newAccess = await refreshAccess();
      if (newAccess) {
        headers["Authorization"] = "Bearer " + newAccess;
        resp = await fetch(url, { ...options, headers });
      }
    }

    // 403 with license-locked → redirect to lockout screen.
    if (resp.status === 403) {
      const body = await resp.clone().json().catch(() => ({}));
      if ((body.detail || "").toLowerCase().includes("license expired")) {
        window.location.href = "license-expired.html";
        throw new Error("SACCO license expired");
      }
    }

    return resp;
  }

  async function requestJson(path, options) {
    const resp = await request(path, options);
    const text = await resp.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }
    if (!resp.ok) {
      const err = new Error(
        (data && (data.detail || data.message)) || "HTTP " + resp.status
      );
      err.status = resp.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  window.SaccoAPI = {
    base: API_BASE,
    getAccess,
    setTokens,
    clearTokens,
    refreshAccess,
    request,
    requestJson,
    login: (payload) =>
      requestJson("/api/v1/login/", { method: "POST", body: payload }),
    me: () => requestJson("/api/v1/me/"),
    dashboard: () => requestJson("/api/v1/me/dashboard/"),
    transactions: (page) =>
      requestJson("/api/v1/me/transactions/" + (page ? "?page=" + page : "")),
    loans: () => requestJson("/api/v1/me/loans/"),
    announcements: () => requestJson("/api/v1/me/announcements/"),
    setPin: (current_pin, new_pin) =>
      requestJson("/api/v1/me/set-pin/", {
        method: "POST",
        body: { current_pin, new_pin },
      }),
  };
})();