// Bestanden in het vak slepen. Zonder JavaScript werkt de gewone knop "Bestanden kiezen" gewoon.
(function () {
  "use strict";
  // Voorkom dat de browser een bestand opent dat net naast het vak wordt losgelaten.
  ["dragover", "drop"].forEach(function (t) {
    window.addEventListener(t, function (e) { e.preventDefault(); });
  });
  document.querySelectorAll("[data-sleepvak]").forEach(function (vak) {
    var invoer = vak.querySelector('input[type="file"]');
    var form = vak.closest("form");
    if (!invoer || !form) return;
    var diepte = 0;
    vak.addEventListener("dragenter", function (e) { e.preventDefault(); diepte++; vak.classList.add("over"); });
    vak.addEventListener("dragover", function (e) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; });
    vak.addEventListener("dragleave", function () { diepte = Math.max(0, diepte - 1); if (!diepte) vak.classList.remove("over"); });
    vak.addEventListener("drop", function (e) {
      e.preventDefault();
      diepte = 0;
      vak.classList.remove("over");
      if (!e.dataTransfer || !e.dataTransfer.files.length) return;
      invoer.files = e.dataTransfer.files;
      vak.classList.add("bezig");
      var status = vak.querySelector("[data-status]");
      if (status) status.textContent = e.dataTransfer.files.length + " bestand(en) worden toegevoegd…";
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    });
    // Kiest iemand bestanden met de knop, dan meteen toevoegen.
    invoer.addEventListener("change", function () {
      if (invoer.files.length) { vak.classList.add("bezig"); if (form.requestSubmit) form.requestSubmit(); else form.submit(); }
    });
  });
})();
