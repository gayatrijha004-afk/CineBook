(function () {
  // Hero carousel: centred slide, neighbours peek in, autoplay, arrows, dots
  var hero = document.getElementById("hero");
  if (hero && hero.children.length) {
    var slides = [].slice.call(hero.children), dots = [].slice.call(document.querySelectorAll("#hdots i")), cur = 0, timer;
    function show(n) {
      cur = (n + slides.length) % slides.length; var s = slides[cur];
      hero.scrollTo({ left: s.offsetLeft - (hero.clientWidth - s.clientWidth) / 2, behavior: "smooth" });
      dots.forEach(function (d, k) { d.classList.toggle("on", k === cur); });
    }
    function nearest() {
      var mid = hero.scrollLeft + hero.clientWidth / 2, best = 0, bd = 1e9;
      slides.forEach(function (s, k) { var d = Math.abs(s.offsetLeft + s.clientWidth / 2 - mid); if (d < bd) { bd = d; best = k; } });
      cur = best; dots.forEach(function (d, k) { d.classList.toggle("on", k === cur); });
    }
    function play() { clearInterval(timer); if (slides.length > 1) timer = setInterval(function () { show(cur + 1); }, 5000); }
    hero.addEventListener("scroll", function () { clearTimeout(hero._t); hero._t = setTimeout(nearest, 80); });
    document.getElementById("hprev").onclick = function () { show(cur - 1); play(); };
    document.getElementById("hnext").onclick = function () { show(cur + 1); play(); };
    dots.forEach(function (d, k) { d.onclick = function () { show(k); play(); }; });
    hero.parentNode.addEventListener("mouseenter", function () { clearInterval(timer); });
    hero.parentNode.addEventListener("mouseleave", play);
    show(0); play();
  }
  // Poster rows: arrow buttons scroll horizontally and hide at the ends
  [].forEach.call(document.querySelectorAll(".hwrap"), function (w) {
    var row = w.querySelector(".hrow"), l = w.querySelector(".hl"), r = w.querySelector(".hr");
    function sync() { l.hidden = row.scrollLeft < 10; r.hidden = row.scrollLeft + row.clientWidth >= row.scrollWidth - 10; }
    l.onclick = function () { row.scrollBy({ left: -row.clientWidth * 0.9, behavior: "smooth" }); };
    r.onclick = function () { row.scrollBy({ left: row.clientWidth * 0.9, behavior: "smooth" }); };
    row.addEventListener("scroll", sync); window.addEventListener("resize", sync); sync();
  });
  // Movies page: collapsible filter sidebar, "expand all" and an active-filters badge
  var ft = document.getElementById("ftoggle"), ml = document.querySelector(".mlayout");
  if (ft && ml) {
    var KEY = "cinebook.filters.collapsed", saved = null;
    try { saved = localStorage.getItem(KEY); } catch (e) {}
    var setCollapsed = function (c) { ml.classList.toggle("collapsed", c); ft.setAttribute("aria-expanded", String(!c)); try { localStorage.setItem(KEY, c ? "1" : "0"); } catch (e) {} };
    setCollapsed(saved === null ? window.innerWidth < 800 : saved === "1");
    ft.addEventListener("click", function () { setCollapsed(!ml.classList.contains("collapsed")); });
    var ff = document.getElementById("ff"), badge = document.getElementById("fbadge"), all = document.getElementById("fall");
    var count = function () {
      var n = 0;
      [].forEach.call(ff.elements, function (e) {
        if (!e.name || e.name === "q" || e.name === "status" || e.name === "sort") return;
        if ((e.type === "checkbox" || e.type === "radio") ? (e.checked && e.value !== "") : (e.value !== "" && e.type !== "button")) n++;
      });
      badge.textContent = n || "";
    };
    count(); ff.addEventListener("change", count);
    all.addEventListener("click", function () {
      var ds = [].slice.call(ml.querySelectorAll(".fside details")), open = ds.some(function (d) { return !d.open; });
      ds.forEach(function (d) { d.open = open; }); all.textContent = open ? "Collapse all" : "Expand all";
    });
  }
  // slide-in menu (opens from the hamburger button)
  var mb = document.getElementById("menubtn"), dr = document.getElementById("drawer"), sc = document.getElementById("scrim");
  if (mb && dr && sc && !mb.dataset.bound) {
    mb.dataset.bound = "1";
    var closeD = function () { dr.classList.remove("open"); sc.classList.remove("on"); dr.setAttribute("aria-hidden", "true"); mb.setAttribute("aria-expanded", "false"); document.body.classList.remove("noscroll"); };
    var openD = function () { dr.classList.add("open"); sc.classList.add("on"); dr.setAttribute("aria-hidden", "false"); mb.setAttribute("aria-expanded", "true"); document.body.classList.add("noscroll"); var f = dr.querySelector("a,button"); if (f) f.focus(); };
    mb.addEventListener("click", function () { if (dr.classList.contains("open")) closeD(); else openD(); });
    sc.addEventListener("click", closeD);
    dr.addEventListener("click", function (e) { if (e.target.closest("[data-close]") || e.target.closest("a")) closeD(); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeD(); });
  }
})();
