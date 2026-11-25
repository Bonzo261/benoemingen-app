// Selecteren in tabellen met vinkjes (benoemingen, documenten). Zonder JavaScript werken de vinkjes gewoon.
(function () {
  "use strict";
  document.querySelectorAll("form[data-bulk]").forEach(function (form) {
    var vakjes = function () { return Array.prototype.slice.call(form.querySelectorAll('tbody input[type="checkbox"]:not([data-alles]), tr input[type="checkbox"]:not([data-alles])')); };
    var alles = form.querySelector("[data-alles]");
    var teller = form.querySelector("[data-teller]");
    var bijwerken = function () {
      var v = vakjes(), n = v.filter(function (x) { return x.checked; }).length;
      if (teller) teller.textContent = n;
      if (alles) { alles.checked = n > 0 && n === v.length; alles.indeterminate = n > 0 && n < v.length; }
    };
    if (alles) alles.addEventListener("change", function () { vakjes().forEach(function (x) { x.checked = alles.checked; }); bijwerken(); });
    form.querySelectorAll("[data-kies]").forEach(function (knop) {
      knop.addEventListener("click", function () {
        var k = knop.getAttribute("data-kies");
        vakjes().forEach(function (x) { x.checked = k === "alle" || (k !== "geen" && x.getAttribute("data-status") === k); });
        bijwerken();
      });
    });
    form.addEventListener("change", bijwerken);
    form.addEventListener("submit", function (e) {
      if (!vakjes().some(function (x) { return x.checked; })) { e.preventDefault(); alert("Selecteer eerst een of meer regels."); }
    });
    bijwerken();
  });
})();
