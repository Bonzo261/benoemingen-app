(function () {
  "use strict";
  var kies = document.getElementById("extern-soort");
  if (!kies) return;
  function toon() {
    document.querySelectorAll(".extern-groep").forEach(function (g) {
      var actief = g.dataset.soort === kies.value;
      g.hidden = !actief;
      g.querySelectorAll("input, select, textarea").forEach(function (el) { el.disabled = !actief; });
    });
  }
  kies.addEventListener("change", toon);
  toon();
})();
