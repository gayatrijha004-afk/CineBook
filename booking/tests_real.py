"""Tests for the 'make it real' fixes: genuine payment verification, honest e-mail, e-mail/username login, password reset,
TMDB posters for Premieres / Coming Soon (all pages, no duplicates) and one-page movie lists. HTTP to TMDB / Razorpay is mocked."""
import hashlib, hmac, io, json, re, smtplib, urllib.error
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from . import releases, services, tmdb
from .models import *
from .tests_flow import Base

U = get_user_model()
LOCMEM = "django.core.mail.backends.locmem.EmailBackend"


# ---------------------------------------------------------------- payments
class RealPayments(Base):
    def test_without_razorpay_keys_no_payment_can_happen(self):
        ref = self.ref(self.hold(self.a, [0]))
        with override_settings(RAZORPAY_KEY_ID="", RAZORPAY_KEY_SECRET=""):
            r = self.post(self.a, f"/bookings/{ref}/pay/"); self.assertEqual(r.status_code, 503); self.assertEqual(Payment.objects.count(), 0)
            self.assertEqual(self.post(self.a, f"/bookings/{ref}/verify/", {"order_id": "sim_x", "payment_id": "sim_pay_1", "signature": "sim"}).status_code, 400)
        self.assertEqual(Booking.objects.get().status, "PENDING")

    def test_signature_alone_is_not_enough_gateway_must_say_captured(self):
        ref = self.ref(self.hold(self.a, [0])); o = self.order(self.a, ref)
        r = self.confirm(self.a, ref, o, pid="pay_f", status="failed")                  # valid signature, but Razorpay says the payment failed
        self.assertEqual(r.status_code, 400); b = Booking.objects.get(); self.assertEqual(b.status, "PENDING"); self.assertEqual(Payment.objects.get().status, "FAILED")
        self.assertEqual(set(b.show_seats.values_list("status", flat=True)), {"HELD"})

    def test_authorized_payment_stays_pending_until_webhook_captures_it(self):
        ref = self.ref(self.hold(self.a, [0])); o = self.order(self.a, ref)
        r = self.confirm(self.a, ref, o, pid="pay_a", status="authorized")
        self.assertEqual(r.status_code, 202); self.assertTrue(r.json()["pending"]); self.assertEqual(Booking.objects.get().status, "PENDING")
        body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {"id": "pay_a", "order_id": o, "amount": 20000}}}}).encode()
        with self.captureOnCommitCallbacks(execute=True):
            Client().post("/payments/webhook/", body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=hmac.new(b"whsec", body, hashlib.sha256).hexdigest())
        self.assertEqual(Booking.objects.get().status, "CONFIRMED")

    def test_wrong_amount_or_wrong_order_at_the_gateway_is_rejected(self):
        ref = self.ref(self.hold(self.a, [0])); o = self.order(self.a, ref)
        self.gw.capture(o, "pay_cheap", 100)                                             # only ₹1 was really paid
        self.assertEqual(self.confirm(self.a, ref, o, pid="pay_cheap").status_code, 400)
        self.gw.capture("order_somebody_else", "pay_other", 20000)
        self.assertEqual(self.confirm(self.a, ref, o, pid="pay_other").status_code, 400)
        self.assertEqual(Booking.objects.get().status, "PENDING")

    def test_gateway_unreachable_never_confirms(self):
        ref = self.ref(self.hold(self.a, [0])); o = self.order(self.a, ref); self.gw.payment.fetch.side_effect = ConnectionError("down")
        r = self.post(self.a, f"/bookings/{ref}/verify/", {"order_id": o, "payment_id": "pay_x", "signature": self.sig(o, "pay_x")})
        self.assertEqual(r.status_code, 502); self.assertEqual(Booking.objects.get().status, "PENDING")

    def test_paying_twice_for_one_booking_refunds_the_second_payment(self):
        ref = self.ref(self.hold(self.a, [0])); o1 = self.order(self.a, ref)
        self.post(self.a, f"/bookings/{ref}/failed/", {"order_id": o1}); o2 = self.order(self.a, ref); self.assertNotEqual(o1, o2)
        self.confirm(self.a, ref, o2, pid="pay_two"); self.assertEqual(Booking.objects.get().status, "CONFIRMED")
        self.confirm(self.a, ref, o1, pid="pay_one")                                     # the customer also finished the first checkout window
        self.assertEqual(Booking.objects.count(), 1); self.assertEqual(Booking.objects.get().status, "CONFIRMED")
        self.assertEqual([p for p, _ in self.gw.refunds], ["pay_one"]); self.assertEqual(Payment.objects.get(razorpay_payment_id="pay_one").status, "REFUNDED")
        self.assertEqual(Payment.objects.get(razorpay_payment_id="pay_two").status, "SUCCESS"); self.assertEqual(self.mail.call_count, 1)

    def test_clicking_pay_extends_the_hold_but_only_up_to_a_cap(self):
        ref = self.ref(self.hold(self.a, [0])); b = Booking.objects.get(); first = b.expires_at
        d = self.post(self.a, f"/bookings/{ref}/pay/").json(); b.refresh_from_db()
        self.assertGreater(b.expires_at, first + timedelta(seconds=200)); self.assertIn("expires_at", d)
        self.assertEqual(set(ShowSeat.objects.filter(booking=b).values_list("held_until", flat=True)), {b.expires_at})
        Booking.objects.update(created_at=timezone.now() - timedelta(minutes=30), expires_at=timezone.now() + timedelta(seconds=30))
        before = Booking.objects.get().expires_at; self.post(self.a, f"/bookings/{ref}/pay/"); self.assertEqual(Booking.objects.get().expires_at, before)   # past the cap: no more extension

    def test_failed_refund_keeps_the_booking_confirmed(self):
        ref, _ = self.booked(); self.gw.payment.refund.side_effect = RuntimeError("gateway down")
        r = self.a.post(f"/bookings/{ref}/cancel/", follow=True)
        self.assertEqual(Booking.objects.get().status, "CONFIRMED"); self.assertIn("refund could not be started", r.content.decode()); self.assertEqual(Refund.objects.count(), 0)

    def test_webhook_with_a_different_amount_is_ignored(self):
        ref = self.ref(self.hold(self.a, [0])); o = self.order(self.a, ref)
        body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {"id": "pay_w", "order_id": o, "amount": 100}}}}).encode()
        Client().post("/payments/webhook/", body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=hmac.new(b"whsec", body, hashlib.sha256).hexdigest())
        self.assertEqual(Booking.objects.get().status, "PENDING")

    def test_nobody_else_can_verify_my_payment(self):
        ref = self.ref(self.hold(self.a, [0])); o = self.order(self.a, ref); self.gw.capture(o, "pay_z", 20000)
        self.assertEqual(self.post(self.b, f"/bookings/{ref}/verify/", {"order_id": o, "payment_id": "pay_z", "signature": self.sig(o, "pay_z")}).status_code, 404)

    def test_confirmed_booking_page_shows_receipt_details(self):
        ref, o = self.booked(); h = self.a.get(f"/bookings/{ref}/").content.decode()
        self.assertIn("pay_test_1", h); self.assertIn(o, h); self.assertIn("Paid ₹400.00", h)


@override_settings(EMAIL_BACKEND=LOCMEM)
class TicketEmail(TestCase):
    def test_ticket_email_with_pdf_reaches_the_customer(self):
        from .tasks import send_ticket_email_now
        show, seats = make_show_for_mail(); u = U.objects.create_user("t", "t@x.com", "Pw-Strong#1", first_name="T")
        b = Booking.objects.create(user=u, show=show, status="CONFIRMED", total=200, seat_labels="A1", expires_at=timezone.now())
        send_ticket_email_now(b.pk); m = mail.outbox[0]
        self.assertEqual(m.to, ["t@x.com"]); self.assertTrue(m.attachments[0][1].startswith(b"%PDF")); self.assertIn("confirmed", m.body)
    def test_without_a_celery_worker_the_email_is_sent_directly(self):
        sync_thread = lambda target, **k: SimpleNamespace(start=target)
        with mock.patch("booking.services.threading.Thread", side_effect=sync_thread), mock.patch("config.celery.app.control.ping", return_value=[]), \
             mock.patch("booking.tasks.send_ticket_email_now") as now, mock.patch("booking.tasks.send_ticket_email.delay") as delay:
            services._queue_ticket_email(5)
        now.assert_called_once_with(5); delay.assert_not_called()
    def test_with_a_worker_it_is_queued(self):
        sync_thread = lambda target, **k: SimpleNamespace(start=target)
        with mock.patch("booking.services.threading.Thread", side_effect=sync_thread), mock.patch("config.celery.app.control.ping", return_value=[{"w": {"ok": "pong"}}]), \
             mock.patch("booking.tasks.send_ticket_email_now") as now, mock.patch("booking.tasks.send_ticket_email.delay") as delay:
            services._queue_ticket_email(5)
        delay.assert_called_once_with(5); now.assert_not_called()

def make_show_for_mail():
    from .tests_flow import make_show
    return make_show()


# ---------------------------------------------------------------- accounts, login, e-mail
REG = {"username": "priya", "first_name": "Priya", "email": "Priya@Example.com", "password1": "Tr1cky-Pass#42", "password2": "Tr1cky-Pass#42"}

@override_settings(LOGIN_EMAIL_ENABLED=False, SITE_URL="http://site.test", EMAIL_BACKEND=LOCMEM)
class Accounts(TestCase):
    def setUp(self): cache.clear(); mail.outbox = []

    def test_registration_saves_a_hashed_password_and_sends_a_welcome_email(self):
        r = Client().post("/accounts/register/", REG, follow=True); u = U.objects.get(username="priya")
        self.assertEqual(u.email, "priya@example.com"); self.assertNotIn("Tr1cky", u.password); self.assertTrue(u.password.startswith("pbkdf2_")); self.assertTrue(u.check_password("Tr1cky-Pass#42"))
        self.assertEqual(len(mail.outbox), 1); self.assertEqual(mail.outbox[0].to, ["priya@example.com"]); self.assertIn("Welcome", mail.outbox[0].subject)
        self.assertIn("welcome e-mail is on its way", r.content.decode()); self.assertTrue(UserProfile.objects.filter(user=u).exists())

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend")
    def test_no_email_is_claimed_when_mail_only_goes_to_the_console(self):
        r = Client().post("/accounts/register/", REG, follow=True); self.assertTrue(U.objects.filter(username="priya").exists())
        self.assertNotIn("on its way", r.content.decode())

    def test_login_notice_goes_out_with_proper_crlf_line_endings(self):
        """Regression: the pre-built login e-mail used bare LF line endings, which strict mail servers refuse."""
        from .notifications import build_login_email
        raw = build_login_email("Eve", "e@x.com").message().as_bytes()
        self.assertGreater(raw.count(b"\r\n"), 50); self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))

    def test_registration_failure_creates_nothing_and_shows_errors(self):
        U.objects.create_user("amit", "amit@x.com", "Pw-Strong#1")
        for bad, text in (({"email": "AMIT@x.com"}, "already exists"), ({"email": "not-an-email"}, "valid email"),
                          ({"password1": "password", "password2": "password"}, "too common"), ({"password2": "Different#123"}, "didn’t match"), ({"username": "amit"}, "already exists")):
            r = Client().post("/accounts/register/", {**REG, **bad}); self.assertEqual(r.status_code, 200); self.assertIn(text, r.content.decode().replace("&#x27;", "’"))
            self.assertFalse(U.objects.filter(username="priya").exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_welcome_mail_failure_does_not_block_registration_or_claim_success(self):
        with mock.patch.object(mail.EmailMultiAlternatives, "send", side_effect=smtplib.SMTPException("down")):
            r = Client().post("/accounts/register/", REG, follow=True)
        self.assertTrue(U.objects.filter(username="priya").exists()); self.assertNotIn("on its way", r.content.decode())

    def test_login_with_email_or_username_and_proper_errors(self):
        U.objects.create_user("priya", "priya@example.com", "Pw-Strong#1")
        for who in ("priya", "priya@example.com", "PRIYA@Example.COM"):
            c = Client(); self.assertEqual(c.post("/accounts/login/", {"username": who, "password": "Pw-Strong#1"}).status_code, 302, who); self.assertIn("_auth_user_id", c.session)
        for who, pw in (("priya@example.com", "wrong"), ("nobody@example.com", "Pw-Strong#1"), ("priya", "")):
            c = Client(); r = c.post("/accounts/login/", {"username": who, "password": pw}); self.assertEqual(r.status_code, 200); self.assertNotIn("_auth_user_id", c.session)
        self.assertIn("Please enter a correct", Client().post("/accounts/login/", {"username": "priya", "password": "x"}).content.decode())
        U.objects.filter(username="priya").update(is_active=False); self.assertEqual(Client().post("/accounts/login/", {"username": "priya@example.com", "password": "Pw-Strong#1"}).status_code, 200)

    def test_ambiguous_email_is_refused(self):
        U.objects.create_user("a1", "same@x.com", "Pw-Strong#1"); U.objects.create_user("a2", "same@x.com", "Pw-Strong#1")
        self.assertEqual(Client().post("/accounts/login/", {"username": "same@x.com", "password": "Pw-Strong#1"}).status_code, 200)
        self.assertEqual(Client().post("/accounts/login/", {"username": "a1", "password": "Pw-Strong#1"}).status_code, 302)

    def test_session_survives_navigation_logout_ends_it_and_pages_are_protected(self):
        U.objects.create_user("priya", "p@x.com", "Pw-Strong#1"); c = Client()
        self.assertEqual(c.get("/bookings/").status_code, 302); self.assertIn("/accounts/login/?next=/bookings/", c.get("/bookings/")["Location"])
        r = c.post("/accounts/login/", {"username": "priya", "password": "Pw-Strong#1", "next": "/bookings/"}); self.assertEqual(r["Location"], "/bookings/")
        for url in ("/", "/movies/", "/bookings/", "/accounts/profile/"): self.assertEqual(c.get(url).status_code, 200)       # still signed in after navigating
        self.assertEqual(c.get("/accounts/logout/").status_code, 405)                                                              # logout is POST-only (CSRF safe)
        self.assertEqual(c.post("/accounts/logout/").status_code, 302); self.assertNotIn("_auth_user_id", c.session)
        self.assertEqual(c.get("/bookings/").status_code, 302)

    def test_a_user_only_sees_their_own_bookings(self):
        from .tests_flow import make_show
        show, _ = make_show(); a = U.objects.create_user("a", "a@x.com", "Pw-Strong#1"); b = U.objects.create_user("b", "b@x.com", "Pw-Strong#1")
        bk = Booking.objects.create(user=a, show=show, status="CONFIRMED", total=200, seat_labels="A1", expires_at=timezone.now())
        cb = Client(); cb.force_login(b); self.assertNotIn("A1", cb.get("/bookings/").content.decode()); self.assertEqual(cb.get(f"/bookings/{bk.ref}/").status_code, 404)
        ca = Client(); ca.force_login(a); self.assertEqual(ca.get(f"/bookings/{bk.ref}/").status_code, 200)


@override_settings(LOGIN_EMAIL_ENABLED=False, SITE_URL="http://site.test", EMAIL_BACKEND=LOCMEM)
class ForgotPassword(TestCase):
    def setUp(self):
        cache.clear(); mail.outbox = []; self.u = U.objects.create_user("priya", "p@x.com", "Old-Pass#123", first_name="Priya")
    def request(self): return Client().post("/accounts/password_reset/", {"email": "P@X.com"})
    def link(self): return re.search(r"http://site\.test(/accounts/reset/\S+)", mail.outbox[-1].body).group(1)

    def test_full_reset_flow_old_password_dies_new_one_works_and_link_is_single_use(self):
        r = self.request(); self.assertEqual(r.status_code, 302); self.assertEqual(len(mail.outbox), 1); self.assertEqual(mail.outbox[0].to, ["p@x.com"])
        link = self.link(); c = Client(); r = c.get(link); self.assertEqual(r.status_code, 302); set_url = r["Location"]            # Django swaps the token for a session key
        self.assertNotIn(re.search(r"/reset/[^/]+/([^/]+)/", link).group(1), set_url)                                               # the token is no longer in the URL
        self.assertEqual(c.get(set_url).status_code, 200)
        r = c.post(set_url, {"new_password1": "123", "new_password2": "123"}); self.assertEqual(r.status_code, 200); self.assertTrue(U.objects.get().check_password("Old-Pass#123"))   # weak: rejected
        r = c.post(set_url, {"new_password1": "Brand-New#456", "new_password2": "Other#456"}); self.assertTrue(U.objects.get().check_password("Old-Pass#123"))                    # mismatch: rejected
        r = c.post(set_url, {"new_password1": "Brand-New#456", "new_password2": "Brand-New#456"}); self.assertEqual(r.status_code, 302)
        u = U.objects.get(); self.assertTrue(u.check_password("Brand-New#456")); self.assertFalse(u.check_password("Old-Pass#123")); self.assertNotIn("Brand-New", u.password)
        self.assertEqual(Client().post("/accounts/login/", {"username": "p@x.com", "password": "Old-Pass#123"}).status_code, 200)      # old password is dead
        self.assertEqual(Client().post("/accounts/login/", {"username": "p@x.com", "password": "Brand-New#456"}).status_code, 302)     # new one works
        again = Client().get(link, follow=True); self.assertIn("invalid or already used", again.content.decode())                      # used link is dead

    def test_expired_link_is_rejected(self):
        self.request(); link = self.link()
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            self.assertIn("invalid or already used", Client().get(link, follow=True).content.decode())
        self.assertTrue(U.objects.get().check_password("Old-Pass#123"))

    def test_reset_links_last_one_hour_and_say_so(self):
        from django.conf import settings
        self.assertEqual(settings.PASSWORD_RESET_TIMEOUT, 3600); self.request(); self.assertIn("1 hour", mail.outbox[0].body); self.assertIn("1 hour", mail.outbox[0].alternatives[0][0])

    def test_garbage_link_and_unknown_email(self):
        self.assertIn("invalid or already used", Client().get("/accounts/reset/Mg/abc-123456789012345678901234567890/", follow=True).content.decode())
        r = Client().post("/accounts/password_reset/", {"email": "nobody@x.com"}); self.assertEqual(r.status_code, 302); self.assertEqual(len(mail.outbox), 0)

    def test_mail_failure_is_reported_honestly_and_the_token_is_not_logged(self):
        with mock.patch.object(mail.EmailMultiAlternatives, "send", side_effect=smtplib.SMTPAuthenticationError(535, b"bad login")), self.assertLogs("booking.forms", "ERROR") as lg:
            r = self.request()
        self.assertEqual(r.status_code, 200); t = r.content.decode(); self.assertIn("could not send the email", t); self.assertNotIn("Check your email", t)
        self.assertNotIn("/accounts/reset/", "\n".join(lg.output))

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend", DEBUG=True)
    def test_console_backend_never_pretends_to_have_sent(self):
        r = self.request(); self.assertEqual(r.status_code, 200); self.assertIn("EMAIL_HOST_USER", r.content.decode()); self.assertNotIn("Check your email", r.content.decode())

    def test_password_reset_for_a_changed_password_invalidates_old_link(self):
        self.request(); link = self.link(); self.u.set_password("Changed#789"); self.u.save()
        self.assertIn("invalid or already used", Client().get(link, follow=True).content.decode())


# ---------------------------------------------------------------- TMDB posters, Premieres, Coming Soon, no pagination
TODAY = lambda: timezone.localdate()

def fake_tmdb(n_hi=60, n_ta=3, per_page=20):
    """A pretend TMDB: Hindi has n_hi releases over several pages (first 25 are recent premieres, rest upcoming); Tamil has a few; others none."""
    def film(i, lang):
        d = TODAY() - timedelta(days=3 + i % 20) if i - 1000 < 25 else TODAY() + timedelta(days=10 + i % 200)
        return dict(id=i, title=f"Film {i}", original_title=f"Film {i}", original_language=lang, release_date=d.isoformat(), poster_path=f"/p{i}.jpg", popularity=100 - (i % 50), adult=False)
    hi = [film(1000 + i, "hi") for i in range(n_hi)] + [dict(film(5000, "hi"), poster_path=None)]                    # one film without a poster is skipped
    ta = [film(2000 + i, "ta") for i in range(n_ta)]
    allf = {f["id"]: f for f in hi + ta}
    def get(path, **p):
        if path == "/discover/movie":
            if "region" not in p and p.get("fallback_ok") is None and get.regional_only: return {"results": [], "total_pages": 1}
            src = {"hi": hi, "ta": ta}.get(p["with_original_language"], []); pg = p.get("page", 1)
            get.calls.append((p["with_original_language"], pg))
            return {"results": src[(pg - 1) * per_page: pg * per_page], "page": pg, "total_pages": max(1, -(-len(src) // per_page))}
        if path.startswith("/movie/"):
            f = allf[int(path.split("/")[2])]
            return dict(f, overview=f"About {f['title']}", runtime=120, genres=[{"name": "Drama"}], credits={"crew": [{"job": "Director", "name": "Dir"}], "cast": [{"name": "Star"}]}, videos={}, release_dates={})
        raise AssertionError(path)
    get.calls, get.regional_only = [], False
    return get

@override_settings(TMDB_API_KEY="test-key", TMDB_READ_TOKEN="", TMDB_SYNC_MAX_PAGES=10)
class PostersAndSync(TestCase):
    def setUp(self):
        cache.clear()
        for t in (mock.patch("booking.tmdb.time.sleep"), mock.patch("booking.releases.time.sleep")): t.start(); self.addCleanup(t.stop)
    def sync(self, **kw):
        g = fake_tmdb(); self.g = g
        with mock.patch("booking.tmdb.http_get_json", side_effect=g): return releases.sync_releases(**kw)

    def test_every_page_is_fetched_and_nothing_is_added_twice(self):
        with self.assertNoLogs("booking.releases", "ERROR"):                                                           # no movie may fail silently
            res = self.sync()
        self.assertEqual((res["found"], res["added"]), (63, 63))                                    # 60 Hindi (3 pages) + 3 Tamil; the poster-less one is skipped
        self.assertIn(("hi", 3), self.g.calls); self.assertEqual(Movie.objects.count(), 63); self.assertFalse(Movie.objects.filter(tmdb_id=5000).exists())
        res2 = self.sync(); self.assertEqual((res2["added"], res2["found"]), (0, 63)); self.assertEqual(Movie.objects.count(), 63)

    def test_stream_shows_every_premiere_and_coming_soon_movie_with_its_own_poster(self):
        self.sync(); r = Client().get("/stream/"); prem, soon = r.context["premieres"], r.context["coming"]
        self.assertEqual(len(prem), 25 + 0); self.assertEqual(len(soon), 38)                                          # far more than the old 12-card limit
        html = r.content.decode(); pairs = dict((alt, src) for src, alt in re.findall(r'<img src="([^"]+)" alt="([^"]+)" loading="lazy"', html))
        for m in prem + soon:
            self.assertEqual(pairs[m.title], f"https://image.tmdb.org/t/p/w500/p{m.tmdb_id}.jpg")                      # the right poster for the right movie
        self.assertEqual(len(set(pairs.values())), len(pairs))                                                         # never the same poster twice
        self.assertNotIn("nopic-t\">Film", html.replace('nopic-t" hidden>', ""))                                       # no empty/fallback cards
        for m in prem: self.assertLessEqual(m.release_date, TODAY())
        for m in soon: self.assertGreater(m.release_date, TODAY())

    def test_movie_list_has_no_pagination_and_lists_everything(self):
        self.sync(); h = Client().get("/movies/?status=coming").content.decode()
        self.assertEqual(Client().get("/movies/?status=coming").context["count"], 38); self.assertEqual(h.count('class="card"'), 38)
        for gone in ("Page 1 of", 'class="pager"', "Next ›", "‹ Prev"): self.assertNotIn(gone, h)
        self.assertIn("(63 found)", Client().get("/movies/?status=all").content.decode()); self.assertEqual(Client().get("/movies/?status=all&page=2").content.decode().count('class="card"'), 63)

    def test_page_limit_is_respected(self):
        res = self.sync(max_pages=2); self.assertEqual(res["found"], 43); self.assertNotIn(("hi", 3), self.g.calls)      # 2 pages x 20 Hindi + 3 Tamil

    def test_tmdb_hard_limit_of_500_pages(self):
        calls = []
        def endless(path, **p): calls.append(p["page"]); return {"results": [], "total_pages": 9000}
        with mock.patch("booking.tmdb.http_get_json", side_effect=endless): list(tmdb.paged("/discover/movie", 99999))
        self.assertEqual(max(calls), 500); self.assertEqual(len(calls), 500)

    def test_worldwide_fallback_when_the_regional_query_is_empty(self):
        g = fake_tmdb(); orig = g
        def only_worldwide(path, **p): return {"results": [], "total_pages": 1} if path == "/discover/movie" and "region" in p else orig(path, **p)
        with mock.patch("booking.tmdb.http_get_json", side_effect=only_worldwide): res = releases.sync_releases()
        self.assertEqual(res["added"], 63)

    def test_catalogue_movie_is_adopted_not_duplicated(self):
        hi = Language.objects.create(name="Hindi"); m = Movie.objects.create(title="Film 1000", description="d", language=hi, duration_min=100, certification="U", release_date=TODAY(), poster="")
        self.sync(); self.assertEqual(Movie.objects.filter(title="Film 1000").count(), 1); m.refresh_from_db(); self.assertEqual((m.tmdb_id, m.poster_path), (1000, "/p1000.jpg"))

    def test_known_movie_without_poster_path_gets_it(self):
        hi = Language.objects.create(name="Hindi"); m = Movie.objects.create(title="Film 1001", tmdb_id=1001, description="d", language=hi, duration_min=100, certification="U", release_date=TODAY(), poster="")
        self.sync(); m.refresh_from_db(); self.assertEqual(m.poster_path, "/p1001.jpg"); self.assertEqual(Movie.objects.filter(tmdb_id=1001).count(), 1)

    def test_a_broken_movie_does_not_stop_the_sync(self):
        g = fake_tmdb()
        def flaky(path, **p):
            if path == "/movie/1003": raise urllib.error.URLError("boom")
            return g(path, **p)
        with mock.patch("booking.tmdb.http_get_json", side_effect=flaky): res = releases.sync_releases()
        self.assertEqual(res["added"], 62)

    def test_rate_limit_429_is_retried(self):
        err = urllib.error.HTTPError("u", 429, "Too Many", {"Retry-After": "0"}, None); ok = mock.MagicMock(); ok.__enter__.return_value.read.return_value = b'{"results": []}'
        with mock.patch("booking.tmdb.urllib.request.urlopen", side_effect=[err, ok]) as u, mock.patch("booking.tmdb.json.load", return_value={"results": []}):
            self.assertEqual(tmdb.http_get_json("/x"), {"results": []})
        self.assertEqual(u.call_count, 2)

    def test_v4_read_token_works_in_either_variable(self):
        seen = []
        def grab(req, timeout=0): seen.append(req); raise RuntimeError("stop")
        with override_settings(TMDB_API_KEY="eyJhbGciOi.v4token.sig", TMDB_READ_TOKEN=""), mock.patch("booking.tmdb.urllib.request.urlopen", side_effect=grab):
            with self.assertRaises(RuntimeError): tmdb.http_get_json("/x")
        self.assertEqual(seen[0].get_header("Authorization"), "Bearer eyJhbGciOi.v4token.sig"); self.assertNotIn("api_key", seen[0].full_url)
        with override_settings(TMDB_API_KEY="v3key", TMDB_READ_TOKEN=""), mock.patch("booking.tmdb.urllib.request.urlopen", side_effect=grab):
            with self.assertRaises(RuntimeError): tmdb.http_get_json("/x")
        self.assertIn("api_key=v3key", seen[1].full_url)

    def test_background_refresh_runs_at_most_once_per_interval_and_never_without_a_key(self):
        with mock.patch("booking.releases.threading.Thread") as T:
            self.assertTrue(releases.maybe_sync()); self.assertFalse(releases.maybe_sync()); self.assertEqual(T.call_count, 1)
        cache.clear()
        with override_settings(TMDB_API_KEY=""), mock.patch("booking.releases.threading.Thread") as T:
            self.assertFalse(releases.maybe_sync()); T.assert_not_called()

    def test_failed_refresh_is_shown_and_retry_is_delayed(self):
        with mock.patch("booking.releases.sync_releases", side_effect=urllib.error.URLError("offline")), mock.patch("booking.releases.close_old_connections"):
            releases._run()                                                       # (normally runs in a background thread, which must close its own DB connection)
        s = releases.status(); self.assertFalse(s["ok"]); self.assertFalse(s["running"]); self.assertFalse(cache.add(releases.LOCK, 1, 5))        # lock stays: no hammering
        h = Client().get("/stream/").content.decode(); self.assertIn("could not be refreshed", h)

    def test_running_refresh_shows_a_loading_notice(self):
        cache.set(releases.RUNNING, 1, 60); h = Client().get("/stream/").content.decode(); self.assertIn("Fetching the latest releases", h)

    def test_stream_without_a_key_explains_how_to_get_movies(self):
        with override_settings(TMDB_API_KEY=""): h = Client().get("/stream/").content.decode()
        self.assertIn("TMDB_API_KEY", h)

    def test_import_command_sync_flag(self):
        from django.core.management import call_command
        g = fake_tmdb(n_hi=3, n_ta=0)
        with mock.patch("booking.tmdb.http_get_json", side_effect=g), mock.patch("booking.tmdb.http_get_bytes", return_value=b"IMG"):
            out = io.StringIO(); call_command("import_tmdb", "--only", "zzz-nothing", "--sync", stdout=out, stderr=io.StringIO())
        self.assertIn("3 added", out.getvalue()); self.assertTrue(Movie.objects.get(tmdb_id=1000).poster)                # CLI also keeps a local copy


class PosterRendering(TestCase):
    def mk(self, title, **kw):
        hi = Language.objects.get_or_create(name="Hindi")[0]
        return Movie.objects.create(title=title, description="d", language=hi, duration_min=100, certification="U", release_date=TODAY(), poster=kw.pop("poster", ""), **kw)
    def test_poster_source_priority(self):
        self.assertEqual(self.mk("A", poster_path="/a.jpg").poster_src, "https://image.tmdb.org/t/p/w500/a.jpg")
        self.assertEqual(self.mk("B", poster="posters/b.jpg").poster_src, "/media/posters/b.jpg")                      # old locally stored posters keep working
        self.assertEqual(self.mk("C").poster_src, "")
    def test_card_has_real_image_a_title_fallback_on_error_and_no_dev_text(self):
        self.mk("Has Poster", poster_path="/x.jpg"); self.mk("No Poster"); h = Client().get("/movies/?status=all").content.decode()
        self.assertIn('src="https://image.tmdb.org/t/p/w500/x.jpg" alt="Has Poster"', h); self.assertIn("onerror=", h); self.assertIn("nopic-t", h)
        self.assertIn('<div class="poster nopic">', h); self.assertNotIn("import_tmdb", h)
    def test_poster_survives_refresh_and_detail_page_uses_it(self):
        m = self.mk("Again", poster_path="/again.jpg"); c = Client()
        for _ in range(2): self.assertIn("https://image.tmdb.org/t/p/w500/again.jpg", c.get(f"/movies/{m.pk}/").content.decode())
