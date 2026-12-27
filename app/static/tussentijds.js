// Tussentijdse benoeming: toon alleen de velden van de gekozen soort (vast of tijdelijk).
(function () {
  var form = document.getElementById("tussentijds");
  if (!form) return;
  function bijwerken() {
    var keuze = form.querySelector('input[name="soort"]:checked');
    var soort = keuze ? keuze.value : "";
    form.querySelectorAll("fieldset[data-soort]").forEach(function (fs) {
      fs.hidden = fs.getAttribute("data-soort") !== soort;
    });
  }
  form.addEventListener("change", bijwerken);
  bijwerken();
})();
