/* Offline detection + banner. */
(function () {
  "use strict";

  function update() {
    const banner = document.getElementById("offline-banner");
    if (!banner) return;
    if (navigator.onLine) {
      banner.style.display = "none";
    } else {
      banner.style.display = "block";
    }
  }

  window.addEventListener("online", update);
  window.addEventListener("offline", update);
  document.addEventListener("DOMContentLoaded", update);
})();