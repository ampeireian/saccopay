/* SaccoPay IndexedDB cache — uses localStorage for simplicity.
   For heavier caching you can swap to idb; localStorage is enough for the
   small payloads (dashboard, transactions, loans, profile). */
(function () {
  "use strict";

  const STORE = {
    dashboard: "saccopay_cache_dashboard",
    transactions: "saccopay_cache_transactions",
    loans: "saccopay_cache_loans",
    profile: "saccopay_cache_profile",
    announcements: "saccopay_cache_announcements",
  };

  function set(key, data) {
    try {
      window.localStorage.setItem(
        STORE[key],
        JSON.stringify({ data, timestamp: Date.now() })
      );
    } catch (e) {
      console.warn("DB set failed", key, e);
    }
  }

  function get(key) {
    try {
      const raw = window.localStorage.getItem(STORE[key]);
      if (!raw) return null;
      return JSON.parse(raw);
    } catch {
      return null;
    }
  }

  function getData(key) {
    const row = get(key);
    return row ? row.data : null;
  }

  function getTimestamp(key) {
    const row = get(key);
    return row ? row.timestamp : null;
  }

  async function getProfile() {
    return getData("profile");
  }

  function clearAll() {
    Object.values(STORE).forEach((k) => window.localStorage.removeItem(k));
  }

  window.SaccoDB = {
    setDashboard: (d) => set("dashboard", d),
    getDashboard: () => get("dashboard"),
    setTransactions: (t) => set("transactions", t),
    getTransactions: () => get("transactions"),
    setLoans: (l) => set("loans", l),
    getLoans: () => get("loans"),
    setProfile: (p) => set("profile", p),
    getProfile,
    setAnnouncements: (a) => set("announcements", a),
    getAnnouncements: () => get("announcements"),
    clearAll,
  };
})();