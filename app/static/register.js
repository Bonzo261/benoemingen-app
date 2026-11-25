(function () {
  "use strict";
  var v = document.getElementById("aanduiding"), t = document.getElementById("tekens");
  if (!v || !t) return;
  var max = parseInt(v.dataset.max || "35", 10);
  function toon() {
    var n = v.value.length;
    t.textContent = n + " van " + max + " tekens" + (n > max ? " – te lang, de Kieswet staat hoogstens " + max + " tekens toe" : "");
    t.className = n > max ? "fout-tekst" : "hint";
  }
  v.addEventListener("input", toon);
  toon();
})();
