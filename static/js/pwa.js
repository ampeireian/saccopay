/* SaccoPay — PWA install + SW registration + offline detection */
(function () {
  "use strict";

  // ------------------------------------------------------------------
  // 1. Service worker registration
  // ------------------------------------------------------------------
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker
        .register("/static/sw.js", { scope: "/" })
        .then((reg) => {
          // If there's a waiting SW (updated), nudge it to activate.
          if (reg.waiting) reg.waiting.postMessage("SKIP_WAITING");
          reg.addEventListener("updatefound", () => {
            const nw = reg.installing;
            if (!nw) return;
            nw.addEventListener("statechange", () => {
              if (nw.state === "installed" && navigator.serviceWorker.controller) {
                // An update is ready; show a toast asking to reload.
                if (window.SaccoPay && window.SaccoPay.toast) {
                  window.SaccoPay.toast(
                    "New version available — reload to update.",
                    "info",
                    10000
                  );
                }
              }
            });
          });
        })
        .catch((err) => console.warn("[PWA] SW registration failed:", err));
    });
  }

  // ------------------------------------------------------------------
  // 2. Install prompt (Android/Chrome/Edge)
  // ------------------------------------------------------------------
  let deferredPrompt = null;

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredPrompt = e;
    const btn = document.querySelector("[data-install-pwa]");
    if (btn) btn.classList.remove("hidden");
  });

  document.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-install-pwa]");
    if (!btn) return;
    e.preventDefault();

    // iOS: no `beforeinstallprompt`, show manual instructions modal.
    if (!deferredPrompt) {
      showIosInstallModal();
      return;
    }
    deferredPrompt.prompt();
    const choice = await deferredPrompt.userChoice;
    deferredPrompt = null;
    btn.classList.add("hidden");
    if (window.SaccoPay && window.SaccoPay.toast) {
      window.SaccoPay.toast(
        choice.outcome === "accepted"
          ? "Installing SaccoPay…"
          : "Installation dismissed.",
        choice.outcome === "accepted" ? "success" : "info"
      );
    }
  });

  window.addEventListener("appinstalled", () => {
    deferredPrompt = null;
    const btn = document.querySelector("[data-install-pwa]");
    if (btn) btn.classList.add("hidden");
    if (window.SaccoPay && window.SaccoPay.toast) {
      window.SaccoPay.toast("SaccoPay installed!", "success");
    }
  });

  // ------------------------------------------------------------------
  // 3. Offline banner
  // ------------------------------------------------------------------
  function updateOfflineBanner() {
    const banner = document.getElementById("offline-banner");
    if (!banner) return;
    if (navigator.onLine) {
      banner.style.display = "none";
    } else {
      banner.style.display = "block";
      banner.textContent =
        "📡 Offline — showing cached data as of " +
        new Date().toLocaleTimeString();
    }
  }

  window.addEventListener("online", updateOfflineBanner);
  window.addEventListener("offline", updateOfflineBanner);
  updateOfflineBanner();

  // ------------------------------------------------------------------
  // 4. iOS manual-install modal
  // ------------------------------------------------------------------
  function showIosInstallModal() {
    let modal = document.getElementById("ios-install-modal");
    if (!modal) {
      modal = document.createElement("div");
      modal.id = "ios-install-modal";
      modal.className = "modal-backdrop is-open";
      modal.setAttribute("aria-hidden", "false");
      modal.innerHTML = `
        <div class="modal" style="max-width:360px;">
          <div class="modal-header">
            <div class="modal-title">Install SaccoPay</div>
            <button class="modal-close" type="button">✕</button>
          </div>
          <div style="font-size:14px; line-height:1.6; color:var(--gray-900);">
            <p>Install SaccoPay on your home screen for offline access:</p>
            <ol style="padding-left:20px; margin:12px 0;">
              <li>Tap the <strong>Share</strong> button in Safari</li>
              <li>Scroll and tap <strong>Add to Home Screen</strong></li>
              <li>Tap <strong>Add</strong></li>
            </ol>
          </div>
        </div>
      `;
      document.body.appendChild(modal);
      modal.querySelector(".modal-close").addEventListener("click", () => {
        modal.classList.remove("is-open");
      });
      modal.addEventListener("click", (ev) => {
        if (ev.target === modal) modal.classList.remove("is-open");
      });
    } else {
      modal.classList.add("is-open");
    }
  }

  // ------------------------------------------------------------------
  // 5. Detect iOS to show the install button on Safari
  // ------------------------------------------------------------------
  const isIos = /iphone|ipad|ipod/i.test(navigator.userAgent);
  const isStandalone =
    window.matchMedia("(display-mode: standalone)").matches ||
    window.navigator.standalone === true;

  if (isIos && !isStandalone) {
    const btn = document.querySelector("[data-install-pwa]");
    if (btn) btn.classList.remove("hidden");
  }
})();