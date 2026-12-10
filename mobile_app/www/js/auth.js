/* SaccoPay auth: login and set-pin flows. */
(function () {
  "use strict";

  function setError(msg) {
    const box = document.getElementById("error");
    if (!box) return;
    if (msg) {
      box.textContent = msg;
      box.classList.remove("hidden");
    } else {
      box.classList.add("hidden");
    }
  }

  function setLoading(on) {
    const btn = document.getElementById("submit-btn");
    if (!btn) return;
    btn.disabled = on;
    btn.textContent = on ? "Please wait…" : btn.dataset.label || btn.textContent;
  }

  async function initLoginScreen() {
    // If already logged in, skip the login screen.
    if (window.SaccoAPI.getAccess()) {
      try {
        await window.SaccoAPI.me();
        // Valid token.
        const profile = await window.SaccoAPI.me();
        if (profile.must_change_password) {
          window.location.href = "set-pin.html";
        } else {
          window.location.href = "dashboard.html";
        }
        return;
      } catch {
        window.SaccoAPI.clearTokens();
      }
    }

    const form = document.getElementById("login-form");
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      setError("");
      setLoading(true);

      const payload = {
        sacco_code: (document.getElementById("sacco_code").value || "").trim().toUpperCase(),
        phone_number: (document.getElementById("phone_number").value || "").trim(),
        pin: (document.getElementById("pin").value || "").trim(),
      };

      try {
        const data = await window.SaccoAPI.login(payload);
        window.SaccoAPI.setTokens(data.access, data.refresh);
        await window.SaccoDB.setProfile(data.user);
        if (data.must_change_password) {
          window.location.href = "set-pin.html";
        } else {
          window.location.href = "dashboard.html";
        }
      } catch (err) {
        setLoading(false);
        const msg =
          (err.data && (err.data.detail || err.data.non_field_errors)) ||
          err.message ||
          "Login failed. Check your details.";
        setError(Array.isArray(msg) ? msg.join(" ") : String(msg));
      }
    });
  }

  async function initSetPinScreen() {
    if (!window.SaccoAPI.getAccess()) {
      window.location.href = "index.html";
      return;
    }
    const form = document.getElementById("set-pin-form");
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      setError("");
      const current_pin = (document.getElementById("current_pin").value || "").trim();
      const new_pin = (document.getElementById("new_pin").value || "").trim();
      const confirm_pin = (document.getElementById("confirm_pin").value || "").trim();

      if (new_pin.length < 4) return setError("PIN must be at least 4 digits.");
      if (new_pin !== confirm_pin) return setError("PINs do not match.");

      setLoading(true);
      try {
        await window.SaccoAPI.setPin(current_pin, new_pin);
        window.location.href = "dashboard.html";
      } catch (err) {
        setLoading(false);
        const msg = (err.data && (err.data.detail || err.data.new_pin)) || err.message;
        setError(Array.isArray(msg) ? msg.join(" ") : String(msg));
      }
    });
  }

  async function logout() {
    window.SaccoAPI.clearTokens();
    window.SaccoDB.clearAll();
  }

  window.SaccoAuth = { initLoginScreen, initSetPinScreen, logout };
})();