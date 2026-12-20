// ShoeBae front-end helpers. No inline scripts anywhere (strict CSP), so behaviour hangs off data- attributes.
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));

  // Service worker (installable app + offline page).
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {}));
  }

  // Auto-submit selects; confirm destructive forms.
  document.addEventListener("change", (e) => {
    const el = e.target;
    if (el.matches("[data-autosubmit]") && !el.form?.hasAttribute("hx-get")) el.form.submit();
    if (el.matches("[data-goto]")) location.href = el.dataset.goto + el.value + "/";
  });
  document.addEventListener("submit", (e) => {
    const form = e.target;
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) e.preventDefault();
  }, true);

  // Close the account menu when clicking elsewhere.
  document.addEventListener("click", (e) => {
    $$(".usermenu[open]").forEach((d) => { if (!d.contains(e.target)) d.removeAttribute("open"); });
  });

  // Default today's date on the offline form.
  $$('input[type="date"]').forEach((i) => { if (!i.value && i.required) i.value = new Date().toISOString().slice(0, 10); });

  // ---- Offline queue for new pairs -------------------------------------------------
  const KEY = "shoebae.queue.v1";
  const readQ = () => { try { return JSON.parse(localStorage.getItem(KEY) || "[]"); } catch { return []; } };
  const writeQ = (q) => localStorage.setItem(KEY, JSON.stringify(q));
  const csrf = () => (document.cookie.match(/(?:^|; )csrftoken=([^;]+)/) || [])[1] || "";

  function showQueue() {
    const n = readQ().length, el = $("#queue-banner");
    if (!el) return;
    el.hidden = n === 0;
    el.textContent = n ? `${n} pair${n > 1 ? "s" : ""} saved on this device, waiting to sync.` : "";
  }
  function showOnline() { const b = $("#offline-banner"); if (b) b.hidden = navigator.onLine; }

  document.addEventListener("submit", (e) => {
    const form = e.target;
    if (!form.matches("[data-offline-queue]") || e.defaultPrevented) return;
    if (navigator.onLine && !form.hasAttribute("data-offline-only")) return;
    e.preventDefault();
    const data = {};
    new FormData(form).forEach((v, k) => { if (typeof v === "string" && k !== "csrfmiddlewaretoken") data[k] = v; });
    data.quick = "1";
    const q = readQ(); q.push({ url: form.getAttribute("action") || location.pathname, data, at: Date.now() }); writeQ(q);
    form.reset(); showQueue();
    if (navigator.onLine) syncQueue();
  });

  let syncing = false;
  async function syncQueue() {
    if (syncing || !navigator.onLine) return;
    const q = readQ(); if (!q.length) return;
    syncing = true;
    const left = [];
    for (const entry of q) {
      try {
        const body = new URLSearchParams(entry.data);
        const res = await fetch(entry.url.split("?")[0] + "?quick=1", {
          method: "POST", body, credentials: "same-origin",
          headers: { "X-CSRFToken": csrf(), "X-Offline-Sync": "1", "Content-Type": "application/x-www-form-urlencoded" },
        });
        if (res.status === 400) continue;          // invalid data: drop it rather than retry forever
        if (!res.ok || res.redirected) left.push(entry); // signed out or server error: keep for later
      } catch { left.push(entry); }
    }
    writeQ(left); syncing = false; showQueue();
  }
  window.addEventListener("online", () => { showOnline(); syncQueue(); });
  window.addEventListener("offline", showOnline);
  showOnline(); showQueue(); syncQueue();

  // ---- Barcode scanning (BarcodeDetector where the browser has it) -------------------
  const scanner = $("[data-scanner]");
  if (scanner) {
    const start = $("#scan-start"), video = $("#scan-video"), status = $("#scan-status");
    if (!("BarcodeDetector" in window) || !navigator.mediaDevices?.getUserMedia) {
      start.hidden = true; $("#scan-unsupported").hidden = false;
    } else {
      start.addEventListener("click", async () => {
        let stream;
        try {
          const detector = new window.BarcodeDetector({ formats: ["upc_a", "upc_e", "ean_13", "ean_8", "code_128"] });
          stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
          video.srcObject = stream; video.hidden = false; await video.play();
          start.hidden = true; status.textContent = "Looking for a barcode…";
          const tick = async () => {
            const codes = await detector.detect(video).catch(() => []);
            if (codes.length) {
              stream.getTracks().forEach((t) => t.stop());
              location.href = "?code=" + encodeURIComponent(codes[0].rawValue);
              return;
            }
            requestAnimationFrame(tick);
          };
          tick();
        } catch (err) {
          status.textContent = "Couldn't open the camera. Allow camera access, or type the number below.";
          if (stream) stream.getTracks().forEach((t) => t.stop());
        }
      });
    }
  }
})();
