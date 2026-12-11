(function () {
  var box = document.getElementById("pay"); if (!box) return;
  var btn = document.getElementById("paybtn"), note = document.getElementById("paynote");
  var csrf = box.querySelector("[name=csrfmiddlewaretoken]").value, order = null;
  function say(m) { note.textContent = m || ""; }
  function post(url, data) {
    return fetch(url, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(data || {}) })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, status: r.status, d: d }; }); });
  }
  // The browser only passes Razorpay's payment id + signature on; the SERVER verifies them and asks Razorpay whether the money was really captured.
  function verify(pid, sig, tries) {
    tries = tries || 0;
    post(box.dataset.verify, { order_id: order.order_id, payment_id: pid, signature: sig }).then(function (x) {
      if (x.ok && x.d.redirect) { location.href = x.d.redirect; return; }
      if (x.status === 202 && tries < 8) { say(x.d.error); setTimeout(function () { verify(pid, sig, tries + 1); }, 3000); return; }   // bank approved, capture still pending
      say(x.status === 202 ? "Your payment is still being processed. Check My Bookings in a minute – it is confirmed automatically." : x.d.error); btn.disabled = false;
    }).catch(function () { say("Network problem while confirming your payment. Do not pay again – check My Bookings in a minute."); btn.disabled = false; });
  }
  function failed(msg) { post(box.dataset.failed, { order_id: order.order_id }).then(function () { say(msg); btn.disabled = false; }); }
  function loadCheckout(cb) {
    if (window.Razorpay) return cb();
    var s = document.createElement("script"); s.src = "https://checkout.razorpay.com/v1/checkout.js"; s.onload = cb;
    s.onerror = function () { say("Could not load the payment window. Check your internet connection and try again."); btn.disabled = false; };
    document.head.appendChild(s);
  }
  btn.addEventListener("click", function () {
    btn.disabled = true; say("");
    post(box.dataset.create).then(function (x) {
      if (!x.ok) { say(x.d.error); btn.disabled = false; return; }
      order = x.d;
      var cd = document.getElementById("cd"); if (cd && order.expires_at) cd.dataset.end = order.expires_at;       // the seat hold was extended for the payment
      loadCheckout(function () {
        new Razorpay({ key: order.key, amount: order.amount, currency: "INR", name: "CineBook", order_id: order.order_id, prefill: { email: order.email, name: order.name },
          theme: { color: "#f84464" },
          handler: function (r) { say("Confirming your payment…"); verify(r.razorpay_payment_id, r.razorpay_signature); },
          modal: { ondismiss: function () { failed("Payment cancelled. You can retry before the timer ends."); } } }).open();
      });
    }).catch(function () { say("Network problem. Please try again."); btn.disabled = false; });
  });
})();
