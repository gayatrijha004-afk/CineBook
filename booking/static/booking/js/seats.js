(function () {
  var root = document.getElementById("seatmap"); if (!root) return;
  var MAX = +root.dataset.max, sel = new Map(), note = document.getElementById("snote");
  var list = document.getElementById("slist"), total = document.getElementById("stotal"), go = document.getElementById("sgo");
  var csrf = root.querySelector("[name=csrfmiddlewaretoken]").value;
  function say(m) { note.textContent = m || ""; }
  function paint(el) { el.className = "seat " + el.dataset.cat + " " + el.dataset.state + (el.dataset.gap ? " gap" : "") + (sel.has(el.dataset.id) ? " sel" : ""); }
  function summary() {
    var v = Array.from(sel.values()); list.textContent = v.length ? v.map(function (s) { return s.label; }).join(", ") : "Select up to " + MAX + " seats";
    total.textContent = "₹" + v.reduce(function (a, s) { return a + s.price; }, 0); go.disabled = !v.length;
  }
  var seats = Array.from(root.querySelectorAll(".seat"));
  seats.forEach(function (el) {
    el.dataset.gap = el.classList.contains("gap") ? "1" : "";
    if (el.dataset.state === "mine") sel.set(el.dataset.id, { label: el.dataset.label, price: +el.dataset.price });
    paint(el);
  });
  summary();
  root.addEventListener("click", function (e) {
    var el = e.target.closest(".seat"); if (!el) return; say("");
    if (el.dataset.state !== "available" && el.dataset.state !== "mine") return;
    var id = el.dataset.id;
    if (sel.has(id)) sel.delete(id);
    else { if (sel.size >= MAX) { say("You can select up to " + MAX + " seats."); return; } sel.set(id, { label: el.dataset.label, price: +el.dataset.price }); }
    paint(el); summary();
  });
  function poll() {
    fetch(root.dataset.status, { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (map) {
      seats.forEach(function (el) {
        var s = map[el.dataset.id]; if (!s || s === el.dataset.state) return;
        if (sel.has(el.dataset.id) && (s === "held" || s === "booked")) { sel.delete(el.dataset.id); say("Seat " + el.dataset.label + " was just taken."); }
        el.dataset.state = s; paint(el);
      });
      summary();
    }).catch(function () {});
  }
  setInterval(poll, 3000);
  go.addEventListener("click", function () {
    go.disabled = true;
    fetch(root.dataset.hold, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify({ seats: Array.from(sel.keys()).map(Number) }) })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (x) { if (x.ok) { location.href = x.d.redirect; } else { say(x.d.error); poll(); summary(); } });
  });
})();
