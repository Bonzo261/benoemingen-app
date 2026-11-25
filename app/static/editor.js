(function () {
  "use strict";
  var ta = document.getElementById("tekst");
  if (!ta) return;

  function vervang(start, eind, tekst, selStart, selEind) {
    ta.focus();
    ta.setRangeText(tekst, start, eind, "end");
    if (selStart !== undefined) ta.setSelectionRange(selStart, selEind);
    ta.dispatchEvent(new Event("input"));
  }

  function voegIn(tekst) {
    vervang(ta.selectionStart, ta.selectionEnd, tekst);
  }

  function omhul(teken) {
    var s = ta.selectionStart, e = ta.selectionEnd, gekozen = ta.value.slice(s, e) || "tekst";
    vervang(s, e, teken + gekozen + teken, s + teken.length, s + teken.length + gekozen.length);
  }

  function regelBegin(prefix) {
    var v = ta.value, s = ta.selectionStart, e = ta.selectionEnd;
    var begin = v.lastIndexOf("\n", s - 1) + 1;
    var eind = v.indexOf("\n", e); if (eind < 0) eind = v.length;
    var regels = v.slice(begin, eind).split("\n").map(function (r) {
      var kaal = r.replace(/^(## |# |- |\[ \] )/, "");
      return r.indexOf(prefix) === 0 ? kaal : prefix + kaal;
    });
    var nieuw = regels.join("\n");
    vervang(begin, eind, nieuw, begin, begin + nieuw.length);
  }

  function blok(token) {
    var v = ta.value, s = ta.selectionStart;
    var voor = s > 0 && v[s - 1] !== "\n" ? "\n" : "";
    var na = v[s] !== undefined && v[s] !== "\n" ? "\n" : "";
    voegIn(voor + token + na + (na ? "" : "\n"));
  }

  document.querySelectorAll(".werkbalk button").forEach(function (b) {
    b.addEventListener("click", function () {
      if (b.dataset.omhul) omhul(b.dataset.omhul);
      else if (b.dataset.regel) regelBegin(b.dataset.regel);
      else if (b.dataset.blok) blok(b.dataset.blok);
    });
  });

  document.querySelectorAll("button.veld").forEach(function (b) {
    b.addEventListener("click", function () { voegIn("{{" + b.dataset.veld + "}}"); });
  });

  var zoek = document.getElementById("veldzoek");
  if (zoek) zoek.addEventListener("input", function () {
    var q = zoek.value.trim().toLowerCase();
    document.querySelectorAll(".veldkiezer details").forEach(function (d) {
      var zichtbaar = 0;
      d.querySelectorAll("li").forEach(function (li) {
        var ok = !q || li.textContent.toLowerCase().indexOf(q) >= 0;
        li.hidden = !ok; if (ok) zichtbaar++;
      });
      d.hidden = zichtbaar === 0;
      if (q && zichtbaar) d.open = true;
    });
  });

  // Ctrl/Cmd+B en +I in de tekst
  ta.addEventListener("keydown", function (ev) {
    if (!(ev.ctrlKey || ev.metaKey)) return;
    if (ev.key === "b") { ev.preventDefault(); omhul("**"); }
    if (ev.key === "i") { ev.preventDefault(); omhul("*"); }
  });

  // waarschuwen bij weggaan zonder opslaan
  var gewijzigd = false;
  ta.addEventListener("input", function () { gewijzigd = true; });
  document.getElementById("editor").addEventListener("submit", function () { gewijzigd = false; });
  window.addEventListener("beforeunload", function (ev) { if (gewijzigd) { ev.preventDefault(); ev.returnValue = ""; } });
})();
