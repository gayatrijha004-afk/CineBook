"""End-to-end tests: payments, permissions, reviews, accounts, login throttling.
Run: python manage.py test booking        (PostgreSQL recommended; booking.tests has the threaded concurrency test)"""
import hashlib, hmac, json
from datetime import datetime, time as dtime, timedelta
from unittest import mock
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from . import services
from .models import *

U = get_user_model()

def make_show(hours=48, seats=10):
    lang = Language.objects.get_or_create(name="Hindi")[0]
    mv = Movie.objects.create(title="Test Movie", description="d", language=lang, duration_min=100, certification="U", release_date=timezone.localdate(), poster="")
    sc = Screen.objects.create(theater=Theater.objects.create(name="PVR", city="Thane", address="a"), number=1)
    show = Show.objects.create(movie=mv, screen=sc, start_time=timezone.now() + timedelta(hours=hours), prices={"SILVER": 200})
    return show, [ShowSeat.objects.create(show=show, seat=Seat.objects.create(screen=sc, row="A", number=i + 1), price=200) for i in range(seats)]

class FakeGateway:
    """Stands in for razorpay.Client (no network): creates orders, answers payment look-ups and creates refunds."""
    def __init__(self):
        self.n, self.paid, self.refunds = 0, {}, []
        self.order = mock.Mock(); self.order.create.side_effect = self._order
        self.payment = mock.Mock(); self.payment.fetch.side_effect = lambda pid: self.paid[pid]; self.payment.refund.side_effect = self._refund
    def _order(self, data):
        self.n += 1; return {"id": f"order_{self.n}"}
    def _refund(self, pid, data):
        self.refunds.append((pid, data)); return {"id": f"rfnd_{pid}"}
    def capture(self, order_id, pid, amount, status="captured", **extra):
        self.paid[pid] = dict({"id": pid, "order_id": order_id, "amount": amount, "currency": "INR", "status": status}, **extra)

@override_settings(DEBUG=True, RAZORPAY_KEY_ID="rzp_test_key", RAZORPAY_KEY_SECRET="secret", RAZORPAY_WEBHOOK_SECRET="whsec", LOGIN_EMAIL_ENABLED=False)
class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.gw = FakeGateway(); p = mock.patch("booking.services._client", return_value=self.gw); p.start(); self.addCleanup(p.stop)
        p = mock.patch("booking.services._queue_ticket_email"); self.mail = p.start(); self.addCleanup(p.stop)
        self.show, self.seats = make_show()
        self.amit = U.objects.create_user("amit", "amit@x.com", "Pw-Strong#1"); self.bina = U.objects.create_user("bina", "bina@x.com", "Pw-Strong#1")
        self.a, self.b = Client(), Client(); self.a.force_login(self.amit); self.b.force_login(self.bina)
    def post(self, c, url, data=None): return c.post(url, json.dumps(data or {}), content_type="application/json")
    def hold(self, c, idx): return self.post(c, f"/shows/{self.show.pk}/hold/", {"seats": [self.seats[i].id for i in idx]})
    def ref(self, r): return r.json()["redirect"].split("/")[2]
    def order(self, c, ref): return self.post(c, f"/bookings/{ref}/pay/").json()["order_id"]
    def sig(self, order, pid): return hmac.new(b"secret", f"{order}|{pid}".encode(), hashlib.sha256).hexdigest()
    def confirm(self, c, ref, order, pid="pay_test_1", status="captured"):
        """What really happens: Razorpay captures the money, the browser sends order+payment id+signature, the SERVER verifies both."""
        if pid not in self.gw.paid: self.gw.capture(order, pid, int(Payment.objects.get(razorpay_order_id=order).amount * 100), status)
        with self.captureOnCommitCallbacks(execute=True):        # TestCase never commits, so run on_commit hooks explicitly
            return self.post(c, f"/bookings/{ref}/verify/", {"order_id": order, "payment_id": pid, "signature": self.sig(order, pid)})
    def booked(self):                                   # a confirmed booking for amit; returns (ref, order)
        ref = self.ref(self.hold(self.a, [0, 1])); o = self.order(self.a, ref); self.confirm(self.a, ref, o); return ref, o

class PaymentFlow(Base):
    def test_happy_path(self):
        ref, _ = self.booked(); b = Booking.objects.get()
        self.assertEqual(b.status, "CONFIRMED"); self.assertEqual(set(b.show_seats.values_list("status", flat=True)), {"BOOKED"})
        self.assertEqual(b.seat_labels, "A1, A2"); self.assertEqual(b.total, 400); self.mail.assert_called_once_with(b.pk)
    def test_duplicate_confirmation_is_idempotent(self):
        ref, o = self.booked(); self.confirm(self.a, ref, o); self.confirm(self.a, ref, o)
        self.assertEqual(Payment.objects.filter(status="SUCCESS").count(), 1); self.assertEqual(self.mail.call_count, 1)
    def test_failed_payment_can_be_retried(self):
        ref = self.ref(self.hold(self.a, [0])); o1 = self.order(self.a, ref)
        self.assertEqual(self.order(self.a, ref), o1)                       # same open order is reused
        self.post(self.a, f"/bookings/{ref}/failed/", {"order_id": o1}); o2 = self.order(self.a, ref)
        self.assertNotEqual(o1, o2); self.assertEqual(Payment.objects.get(razorpay_order_id=o1).status, "FAILED")
        self.confirm(self.a, ref, o2); self.assertEqual(Booking.objects.get().status, "CONFIRMED")
    def test_late_payment_is_refunded_when_seat_was_taken(self):
        ref = self.ref(self.hold(self.a, [0])); o = self.order(self.a, ref)
        Booking.objects.update(expires_at=timezone.now() - timedelta(seconds=1)); ShowSeat.objects.update(held_until=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.hold(self.b, [0]).status_code, 200)             # bina takes the expired seat
        self.confirm(self.a, ref, o)
        self.assertEqual(Booking.objects.get(ref=ref).status, "FAILED"); self.assertEqual(Refund.objects.count(), 1)
        self.assertEqual(ShowSeat.objects.get(pk=self.seats[0].pk).status, "HELD")      # bina keeps it
    def test_cancel_refunds_and_frees_seats(self):
        ref, _ = self.booked(); self.a.post(f"/bookings/{ref}/cancel/")
        self.assertEqual(Booking.objects.get().status, "CANCELLED"); self.assertEqual(Refund.objects.count(), 1)
        self.assertEqual(set(ShowSeat.objects.filter(pk__in=[s.pk for s in self.seats[:2]]).values_list("status", flat=True)), {"AVAILABLE"})
    def test_cancel_blocked_within_two_hours(self):
        ref, _ = self.booked(); Show.objects.update(start_time=timezone.now() + timedelta(minutes=30)); self.a.post(f"/bookings/{ref}/cancel/")
        self.assertEqual(Booking.objects.get().status, "CONFIRMED"); self.assertEqual(Refund.objects.count(), 0)

class Seats(Base):
    def test_second_user_cannot_take_held_seat(self):
        self.assertEqual(self.hold(self.a, [0]).status_code, 200); self.assertEqual(self.hold(self.b, [0]).status_code, 409)
    def test_limits_and_bad_input(self):
        self.assertEqual(self.hold(self.a, range(9)).status_code, 400)
        self.assertEqual(self.post(self.a, f"/shows/{self.show.pk}/hold/", {"seats": [999999]}).status_code, 409)
        self.assertEqual(self.post(self.a, f"/shows/{self.show.pk}/hold/", {"seats": ["x"]}).status_code, 400)
    def test_expired_hold_frees_seat(self):
        self.hold(self.a, [0]); Booking.objects.update(expires_at=timezone.now() - timedelta(seconds=1)); services.release_expired_holds()
        self.assertEqual(self.hold(self.b, [0]).status_code, 200)
    def test_user_can_change_selection(self):
        self.hold(self.a, [0, 1]); self.assertEqual(self.hold(self.a, [1, 2]).status_code, 200)
        self.assertEqual(ShowSeat.objects.get(pk=self.seats[0].pk).status, "AVAILABLE"); self.assertEqual(Booking.objects.filter(status="PENDING").count(), 1)

class Signatures(Base):
    def test_checkout_signature_is_verified_server_side(self):
        ref = self.ref(self.hold(self.a, [0])); b = Booking.objects.get(); Payment.objects.create(booking=b, razorpay_order_id="order_T", amount=b.total)
        self.gw.capture("order_T", "pay_T", 20000)
        bad = self.post(self.a, f"/bookings/{ref}/verify/", {"order_id": "order_T", "payment_id": "pay_T", "signature": "forged"})
        self.assertEqual(bad.status_code, 400); self.assertEqual(Booking.objects.get().status, "PENDING")
        sig = hmac.new(b"secret", b"order_T|pay_T", hashlib.sha256).hexdigest()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(self.a, f"/bookings/{ref}/verify/", {"order_id": "order_T", "payment_id": "pay_T", "signature": sig}).status_code, 200)
        self.assertEqual(Booking.objects.get().status, "CONFIRMED")
    @override_settings(RAZORPAY_KEY_SECRET="", RAZORPAY_WEBHOOK_SECRET="")
    def test_empty_secret_never_validates(self):
        self.assertFalse(services.verify_checkout_signature("o", "p", hmac.new(b"", b"o|p", hashlib.sha256).hexdigest()))
        self.assertFalse(services.verify_webhook_signature(b"{}", hmac.new(b"", b"{}", hashlib.sha256).hexdigest()))
    def test_webhook(self):
        ref = self.ref(self.hold(self.a, [0])); b = Booking.objects.get(); Payment.objects.create(booking=b, razorpay_order_id="order_W", amount=b.total)
        body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {"id": "pay_W", "order_id": "order_W"}}}}).encode()
        def hit(sig):
            with self.captureOnCommitCallbacks(execute=True):
                return Client().post("/payments/webhook/", body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=sig).status_code
        self.assertEqual(hit("nope"), 400); self.assertEqual(Booking.objects.get().status, "PENDING")
        good = hmac.new(b"whsec", body, hashlib.sha256).hexdigest(); self.assertEqual(hit(good), 200); self.assertEqual(hit(good), 200)    # replay is harmless
        self.assertEqual(Booking.objects.get().status, "CONFIRMED"); self.assertEqual(self.mail.call_count, 1)

class Permissions(Base):
    def test_other_users_cannot_see_booking_or_ticket(self):
        ref, _ = self.booked()
        for url in (f"/bookings/{ref}/", f"/bookings/{ref}/ticket.pdf"): self.assertEqual(self.b.get(url).status_code, 404)
        self.assertEqual(self.b.post(f"/bookings/{ref}/cancel/").status_code, 404)
    def test_owner_gets_pdf_ticket_with_valid_qr_link(self):
        ref, _ = self.booked(); r = self.a.get(f"/bookings/{ref}/ticket.pdf"); self.assertTrue(r.content.startswith(b"%PDF"))
        from .tickets import verify_url
        self.assertIn("Valid ticket", Client().get(verify_url(Booking.objects.get().ref).replace("http://127.0.0.1:8000", "")).content.decode())
        self.assertIn("not recognised", Client().get(f"/verify/{Booking.objects.get().ref}/deadbeef/").content.decode())
    def test_login_required_endpoints(self):
        anon = Client()
        for url in ("/bookings/", "/accounts/profile/", f"/shows/{self.show.pk}/seats/"): self.assertEqual(anon.get(url).status_code, 302)
        self.assertEqual(anon.post(f"/shows/{self.show.pk}/hold/").status_code, 302)
    def test_dashboard_and_exports_are_staff_only(self):
        for url in ("/dashboard/", "/dashboard/export/bookings.csv"):
            self.assertEqual(self.a.get(url).status_code, 302)
        staff = Client(); staff.force_login(U.objects.create_user("boss", "b@x.com", "x", is_staff=True))
        self.assertEqual(staff.get("/dashboard/").status_code, 200); self.assertEqual(staff.get("/dashboard/export/nope.csv").status_code, 404)

class Reviews(Base):
    def test_only_attendees_can_review(self):
        post = lambda: self.a.post(f"/movies/{self.show.movie_id}/review/", {"rating": 5, "text": "great"})
        post(); self.assertEqual(Review.objects.count(), 0)
        past = Show.objects.create(movie=self.show.movie, screen=self.show.screen, start_time=timezone.now() - timedelta(days=1))
        Booking.objects.create(user=self.amit, show=past, status="CONFIRMED", total=200, expires_at=timezone.now())
        post(); self.assertEqual(Review.objects.count(), 1); self.assertEqual(Movie.objects.get().avg_rating, 5)
        self.a.post(f"/movies/{self.show.movie_id}/review/", {"rating": 9}); self.assertEqual(Review.objects.get().rating, 5)

class Accounts(Base):
    reg = {"username": "priya", "first_name": "Priya", "email": "p@x.com", "password1": "Tr1cky-Pass#42", "password2": "Tr1cky-Pass#42"}
    def test_weak_password_and_duplicate_email_rejected(self):
        Client().post("/accounts/register/", {**self.reg, "password1": "password", "password2": "password"}); self.assertFalse(U.objects.filter(username="priya").exists())
        Client().post("/accounts/register/", {**self.reg, "email": "AMIT@x.com"}); self.assertFalse(U.objects.filter(username="priya").exists())
        Client().post("/accounts/register/", self.reg); self.assertTrue(U.objects.filter(username="priya").exists())
    def test_login_is_throttled_after_five_failures(self):
        c = Client()
        for _ in range(5): c.post("/accounts/login/", {"username": "amit", "password": "wrong"})
        r = c.post("/accounts/login/", {"username": "amit", "password": "Pw-Strong#1"})
        self.assertIn("Too many failed attempts", r.content.decode()); self.assertNotIn("_auth_user_id", c.session)
        self.assertTrue(Client().login(username="bina", password="Pw-Strong#1"))      # other accounts unaffected
        self.assertEqual(Client().post("/accounts/login/", {"username": "bina", "password": "Pw-Strong#1"}).status_code, 302)


class Discovery(Base):
    def setUp(self):
        super().setUp(); today = timezone.localdate(); tom = today + timedelta(days=1)
        at = lambda d, h: timezone.make_aware(datetime.combine(d, dtime(h)))
        self.mv_a, self.hindi, self.today, self.tom = self.show.movie, self.show.movie.language, today, tom
        self.mv_a.genres.add(Genre.objects.create(name="Drama")); Show.objects.filter(pk=self.show.pk).update(start_time=at(tom, 9))
        eng = Language.objects.create(name="English")
        self.mv_b = Movie.objects.create(title="Other Film", description="d", language=eng, duration_min=120, certification="A", release_date=today - timedelta(days=100), poster="", avg_rating=4.5)
        self.mv_b.genres.add(Genre.objects.create(name="Action"))
        self.inox = Theater.objects.create(name="INOX", city="Mumbai", address="b")
        Show.objects.create(movie=self.mv_b, screen=Screen.objects.create(theater=self.inox, number=1), start_time=at(tom, 21), prices={"SILVER": 350})
        self.mv_c = Movie.objects.create(title="Coming Film", description="d", language=self.hindi, duration_min=90, certification="UA13", release_date=today + timedelta(days=20), poster="")
    def titles(self, qs=""): return [m.title for m in Client().get("/movies/?" + qs).context["page"]]
    def test_every_filter_and_sort(self):
        T = lambda qs: set(self.titles(qs))
        self.assertEqual(T(""), {"Test Movie", "Other Film"})                      # default tab = Now Showing (bookable movies only)
        self.assertEqual(T("status=all"), {"Test Movie", "Other Film", "Coming Film"})
        eng = Language.objects.get(name="English")
        self.assertEqual(T(f"language={self.hindi.id}&language={eng.id}"), {"Test Movie", "Other Film"})   # multi-select
        self.assertEqual(T(f"genre={self.mv_a.genres.first().id}&genre={self.mv_b.genres.first().id}"), {"Test Movie", "Other Film"})
        self.assertEqual(T("cert=A&cert=U"), {"Test Movie", "Other Film"})
        self.assertEqual(T("city=Thane"), {"Test Movie"}); self.assertEqual(T("city=Mumbai"), {"Other Film"})
        self.assertEqual(T("status=coming"), {"Coming Film"}); self.assertEqual(T("status=showing"), {"Test Movie", "Other Film"})
        self.assertEqual(T("cert=A"), {"Other Film"}); self.assertEqual(T("rating=4"), {"Other Film"})
        self.assertEqual(T(f"language={self.hindi.id}&status=all"), {"Test Movie", "Coming Film"})
        self.assertEqual(T(f"theater={self.inox.id}"), {"Other Film"}); self.assertEqual(T("q=Other"), {"Other Film"})
        self.assertEqual(T("slot=morning"), {"Test Movie"}); self.assertEqual(T("slot=night"), {"Other Film"}); self.assertEqual(T("slot=afternoon"), set())
        self.assertEqual(T(f"date={self.tom}"), {"Test Movie", "Other Film"}); self.assertEqual(T(f"date={self.today + timedelta(days=5)}"), set())
        self.assertEqual(T("max_price=250"), {"Test Movie"})
        self.assertEqual(self.titles("sort=price&status=all"), ["Test Movie", "Other Film", "Coming Film"])
        self.assertEqual(self.titles("sort=price_desc&status=all"), ["Other Film", "Test Movie", "Coming Film"])
        self.assertEqual(self.titles("sort=rating")[0], "Other Film")
        self.assertIn("(2 found)", Client().get("/movies/?status=showing").content.decode())
    def test_recently_viewed_and_recommendations(self):
        c = Client(); c.get(f"/movies/{self.mv_a.pk}/"); home = c.get("/")
        self.assertIn("Recently Viewed", home.content.decode())
        self.assertEqual([m.title for m in home.context["viewed"]], ["Test Movie"])
        self.assertIn("Coming Film", [m.title for m in home.context["recommended"]])         # same language/genre family, not yet seen
        self.assertNotIn("Test Movie", [m.title for m in home.context["recommended"]])
    def test_similar_movies_use_genre_and_language(self):
        sim = [m.title for m in Client().get(f"/movies/{self.mv_a.pk}/").context["similar"]]
        self.assertIn("Coming Film", sim); self.assertNotIn("Other Film", sim)               # same language yes, nothing shared with Other Film
        self.assertIn("U/A 13+", Client().get(f"/movies/{self.mv_c.pk}/").content.decode())

class ReviewsAndHistory(Base):
    def test_review_only_after_show_has_ended(self):
        s = Show.objects.create(movie=self.show.movie, screen=self.show.screen, start_time=timezone.now() - timedelta(minutes=30))   # 100-min movie still running
        Booking.objects.create(user=self.amit, show=s, status="CONFIRMED", total=200, expires_at=timezone.now())
        post = lambda: self.a.post(f"/movies/{self.show.movie_id}/review/", {"rating": 5, "text": "x"})
        post(); self.assertEqual(Review.objects.count(), 0)
        Show.objects.filter(pk=s.pk).update(start_time=timezone.now() - timedelta(hours=3)); post(); self.assertEqual(Review.objects.count(), 1)
    def test_profile_shows_payment_history(self):
        self.booked(); h = self.a.get("/accounts/profile/").content.decode()
        self.assertIn("Payment history", h); self.assertIn("pay_test_1", h); self.assertIn("Success", h)


import smtplib
from email.mime.base import MIMEBase
from django.contrib.auth.signals import user_logged_in
from django.core import mail

@override_settings(LOGIN_EMAIL_ENABLED=True, LOGIN_EMAIL_ASYNC=False, SITE_URL="http://site.test", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class LoginEmails(TestCase):
    def setUp(self):
        cache.clear(); mail.outbox = []
        self.u = U.objects.create_user("priya", "priya@x.com", "Pw-Strong#1", first_name="Priya")
    def login(self, pw="Pw-Strong#1"): return Client().post("/accounts/login/", {"username": "priya", "password": pw})
    def test_email_after_successful_login(self):
        self.assertEqual(self.login().status_code, 302); self.assertEqual(len(mail.outbox), 1); m = mail.outbox[0]
        self.assertEqual(m.subject, "Welcome Back to CineBook! 🎬"); self.assertEqual(m.to, ["priya@x.com"])
        self.assertIn("Priya", m.body); self.assertIn("Discover. Book. Enjoy.", m.body)
        html, mime = m.alternatives[0][0], m.alternatives[0][1]
        self.assertEqual(mime, "text/html"); self.assertIn("Welcome back, Priya!", html); self.assertIn("http://site.test/movies/", html); self.assertIn("Explore Movies", html)
        raw = m.message().as_string()                    # works on Django 5 and 6
        self.assertIn("cid:cinebook-logo", html); self.assertIn("multipart/related", raw); self.assertIn("Content-ID: <cinebook-logo>", raw)
        for text in (m.body, html): self.assertNotIn("Pw-Strong", text); self.assertNotIn("password=", text.lower())
    def test_no_email_after_failed_login(self):
        self.assertEqual(self.login("wrong").status_code, 200); self.assertEqual(len(mail.outbox), 0)
    def test_every_successful_login_sends_but_one_login_sends_once(self):
        self.login(); cache.clear(); self.login(); self.assertEqual(len(mail.outbox), 2)          # two genuine logins
        cache.clear(); mail.outbox = []
        user_logged_in.send(sender=U, request=None, user=self.u); user_logged_in.send(sender=U, request=None, user=self.u)
        self.assertEqual(len(mail.outbox), 1)                                                     # duplicate signal -> one e-mail
    def test_smtp_failure_does_not_block_login(self):
        with mock.patch.object(mail.EmailMultiAlternatives, "send", side_effect=smtplib.SMTPException("down")):
            c = Client(); r = c.post("/accounts/login/", {"username": "priya", "password": "Pw-Strong#1"})
        self.assertEqual(r.status_code, 302); self.assertIn("_auth_user_id", c.session)
    def test_cache_failure_does_not_block_login(self):
        with mock.patch("booking.signals.cache.add", side_effect=RuntimeError("redis down")):
            c = Client(); r = c.post("/accounts/login/", {"username": "priya", "password": "Pw-Strong#1"})
        self.assertEqual(r.status_code, 302); self.assertIn("_auth_user_id", c.session)
    @override_settings(LOGIN_EMAIL_ASYNC=True)
    def test_default_mode_sends_in_background_thread(self):
        with mock.patch("booking.signals.threading.Thread") as T:
            self.assertEqual(self.login().status_code, 302)
        T.return_value.start.assert_called_once()
    def test_signup_login_gets_no_welcome_back_mail(self):
        Client().post("/accounts/register/", {"username": "new", "first_name": "New", "email": "n@x.com", "password1": "Tr1cky-Pass#42", "password2": "Tr1cky-Pass#42"})
        self.assertTrue(U.objects.filter(username="new").exists())
        self.assertNotIn("Welcome Back to CineBook! 🎬", [m.subject for m in mail.outbox])             # only the one-time sign-up welcome e-mail, never "welcome back"
    def test_user_without_email_and_html_escaping(self):
        U.objects.filter(pk=self.u.pk).update(first_name="<b>X</b>"); self.login(); self.assertIn("&lt;b&gt;X&lt;/b&gt;", mail.outbox[0].alternatives[0][0])
        mail.outbox = []; cache.clear(); U.objects.filter(pk=self.u.pk).update(email=""); self.assertEqual(self.login().status_code, 302); self.assertEqual(len(mail.outbox), 0)

class Design(Base):
    def test_home_page_sections(self):
        h = Client().get("/").content.decode()
        for t in ("Special Offers", "Combo Offers", "Premium Experience", 'class="mband"', "Discover. Book. Enjoy.", "Test Movie", "Now Showing", 'class="slide'): self.assertIn(t, h)
        for url in ("/movies/?status=showing&max_price=200", "/movies/?sort=price_desc", "/movies/?status=coming"): self.assertEqual(Client().get(url).status_code, 200)
    def test_movies_page_has_collapsible_filters(self):
        Genre.objects.create(name="Drama"); Language.objects.get_or_create(name="Hindi")
        h = Client().get("/movies/").content.decode()
        for t in ('id="ftoggle"', 'id="fside"', 'id="fall"', 'name="language"', 'name="genre"', "Languages", "Genres"): self.assertIn(t, h)


import io, re
from django.core.management import call_command
from django.core.management.base import CommandError

class Coupons(Base):
    def setUp(self):
        super().setUp(); now = timezone.now(); end = now + timedelta(days=5)
        self.flat = Offer.objects.create(code="flat100", title="Flat 100", kind="FLAT", value=100, min_amount=300, valid_to=end)
        self.pct = Offer.objects.create(code="PCT20", title="20%", kind="PERCENT", value=20, max_discount=50, valid_to=end)
    def apply(self, ref, code, c=None): return (c or self.a).post(f"/bookings/{ref}/coupon/", {"code": code}, follow=True)
    def booking(self, idx=(0, 1, 2)): return self.ref(self.hold(self.a, list(idx)))
    def test_flat_coupon_changes_total_payment_amount_and_books(self):
        ref = self.booking(); self.assertIn("applied", self.apply(ref, " Flat100 ").content.decode())
        b = Booking.objects.get(); self.assertEqual((b.coupon, b.discount, b.total, b.list_price), ("FLAT100", 100, 500, 600))
        o = self.order(self.a, ref); self.assertEqual(Payment.objects.get().amount, 500); self.confirm(self.a, ref, o)
        b.refresh_from_db(); self.assertEqual((b.status, b.total), ("CONFIRMED", 500))
    def test_percent_is_capped_and_leaves_at_least_one_rupee(self):
        ref = self.booking(); self.apply(ref, "PCT20"); self.assertEqual(Booking.objects.get().total, 550)          # 20% of 600 = 120, capped at 50
        self.assertEqual(Offer(kind="FLAT", value=500).discount_for(300), 299)
    def test_invalid_expired_below_minimum_and_other_movie_codes_are_refused(self):
        ref = self.booking([0]); self.assertIn("Add tickets worth", self.apply(ref, "FLAT100").content.decode())        # 200 < 300 minimum
        self.assertIn("invalid or has expired", self.apply(ref, "NOPE").content.decode())
        Offer.objects.filter(pk=self.pct.pk).update(valid_to=timezone.now() - timedelta(minutes=1)); self.assertIn("invalid or has expired", self.apply(ref, "PCT20").content.decode())
        other = Movie.objects.create(title="Other", description="d", language=self.show.movie.language, duration_min=90, certification="U", release_date=timezone.localdate(), poster="")
        Offer.objects.create(code="OTHER", title="o", kind="FLAT", value=10, movie=other, valid_to=timezone.now() + timedelta(days=1)); self.assertIn("another movie", self.apply(ref, "OTHER").content.decode())
        self.assertEqual(Booking.objects.get().discount, 0)
    def test_per_user_limit_and_remove(self):
        Offer.objects.filter(pk=self.flat.pk).update(per_user_limit=1)
        Booking.objects.create(user=self.amit, show=self.show, status="CONFIRMED", coupon="FLAT100", total=100, expires_at=timezone.now())
        ref = self.booking(); self.assertIn("already used", self.apply(ref, "FLAT100").content.decode())
        self.apply(ref, "PCT20"); self.assertEqual(Booking.objects.get(ref=ref).total, 550)
        self.a.post(f"/bookings/{ref}/coupon/remove/"); b = Booking.objects.get(ref=ref); self.assertEqual((b.total, b.discount, b.coupon), (600, 0, ""))
    def test_open_payment_order_is_replaced_when_the_amount_changes(self):
        ref = self.booking(); o1 = self.order(self.a, ref); self.apply(ref, "FLAT100"); o2 = self.order(self.a, ref)
        self.assertNotEqual(o1, o2); self.assertEqual(Payment.objects.get(razorpay_order_id=o1).status, "FAILED"); self.assertEqual(Payment.objects.get(razorpay_order_id=o2).amount, 500)
    def test_payment_on_the_old_order_keeps_the_books_equal_to_what_was_paid(self):
        ref = self.booking(); o1 = self.order(self.a, ref); self.apply(ref, "FLAT100"); self.confirm(self.a, ref, o1)    # customer paid the old (full) price
        b = Booking.objects.get(); self.assertEqual((b.status, b.total, b.discount), ("CONFIRMED", 600, 0))
    def test_cannot_touch_someone_elses_booking(self):
        ref = self.booking(); self.assertEqual(self.b.post(f"/bookings/{ref}/coupon/", {"code": "FLAT100"}).status_code, 404)
    def test_booking_page_shows_coupon_box_and_discount_rows(self):
        ref = self.booking(); h = self.a.get(f"/bookings/{ref}/").content.decode(); self.assertIn("Have a coupon code?", h); self.assertIn("FLAT100 · ", h)
        self.apply(ref, "FLAT100"); h = self.a.get(f"/bookings/{ref}/").content.decode(); self.assertIn("Subtotal", h); self.assertIn("−₹100", h); self.assertIn("Pay ₹500", h)

class PagesAndMenu(Base):
    def test_poster_ribbons(self):
        self.assertIn("PREMIERE", Client().get("/").content.decode())                      # released today
        Offer.objects.create(code="CINE1", title="t", kind="PERCENT", value=15, movie=self.show.movie, valid_to=timezone.now() + timedelta(days=3))
        h = Client().get("/").content.decode(); self.assertIn("15% OFF", h); self.assertIn('class="ribbon"', h)
    def test_new_pages(self):
        Offer.objects.create(code="HELLO", title="Hello deal", description="desc", kind="FLAT", value=50, valid_to=timezone.now() + timedelta(days=3))
        o = Client().get("/offers/").content.decode(); [self.assertIn(t, o) for t in ("Hello deal", "HELLO", "₹50 OFF", "Copy code")]
        t = Client().get("/theaters/").content.decode(); [self.assertIn(x, t) for x in ("PVR", "View shows", "Thane")]
        st = Client().get("/stream/").content.decode(); [self.assertIn(x, st) for x in ("STREAM", "Premieres", "Coming Soon")]
        self.assertEqual(Client().get(f"/movies/?theater={Theater.objects.get().id}").status_code, 200)
    def test_header_and_nav(self):
        h = Client().get("/").content.decode()
        for t in ('class="hleft"', 'class="hright"', "Stream", "Coming Soon", "Theatres", "Offers", 'id="menubtn"', 'id="drawer"'): self.assertIn(t, h)
    def test_menu_by_role(self):
        anon = Client().get("/").content.decode()
        for t in ("Login / Register", "Admin Login", "Offers &amp; Discounts", "Login to view your profile"): self.assertIn(t, anon)
        self.assertNotIn('href="/dashboard/"', anon); self.assertNotIn("Sign out", anon)
        user = self.a.get("/").content.decode()
        for t in ("My Profile", "My Bookings", "Sign out", "Admin Login"): self.assertIn(t, user)
        self.assertNotIn('href="/dashboard/"', user); self.assertNotIn("Admin Panel", user)
        staff = Client(); staff.force_login(U.objects.create_user("boss", "b@x.com", "x", is_staff=True)); st = staff.get("/").content.decode()
        for t in ('href="/dashboard/"', 'href="/admin/"', "Admin Panel", "Dashboard", "Sign out"): self.assertIn(t, st)
        self.assertNotIn("Admin Login", st)

@override_settings(LOGIN_EMAIL_ENABLED=False, SITE_URL="http://site.test", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PasswordResetMail(TestCase):
    def setUp(self):
        mail.outbox = []; self.u = U.objects.create_user("priya", "p@x.com", "Pw-Strong#1", first_name="Priya")
    def test_html_reset_email_with_a_working_link(self):
        r = Client().post("/accounts/password_reset/", {"email": "p@x.com"}); self.assertEqual(r.status_code, 302); self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]; link = re.search(r"http://site\.test/accounts/reset/\S+", m.body).group(0); html = m.alternatives[0][0]
        self.assertIn(link, html); self.assertIn("Priya", html); self.assertIn("Reset password", html); self.assertEqual(m.alternatives[0][1], "text/html"); self.assertEqual(m.to, ["p@x.com"])
        self.assertEqual(Client().get(link.replace("http://site.test", "")).status_code, 302)                          # token accepted -> set-password page
    def test_unknown_address_gets_the_same_answer_and_no_mail(self):
        r = Client().post("/accounts/password_reset/", {"email": "nobody@x.com"}); self.assertEqual(r.status_code, 302); self.assertEqual(len(mail.outbox), 0)
    def test_mail_server_down_does_not_crash_the_page(self):
        with mock.patch.object(mail.EmailMultiAlternatives, "send", side_effect=smtplib.SMTPException("down")):
            r = Client().post("/accounts/password_reset/", {"email": "p@x.com"})
        self.assertEqual(r.status_code, 200); self.assertIn("could not send the email", r.content.decode())       # honest answer: NOT "check your email"
        self.assertNotIn("Check your email", r.content.decode())

class AdminHelpers(TestCase):
    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_make_admin_and_test_email_commands(self):
        u = U.objects.create_user("priya", "p@x.com", "x"); call_command("make_admin", "priya", stdout=io.StringIO()); u.refresh_from_db()
        self.assertTrue(u.is_staff and u.is_superuser)
        with self.assertRaises(CommandError): call_command("make_admin", "ghost")
        mail.outbox = []; call_command("test_email", "x@y.com", stdout=io.StringIO()); self.assertEqual(len(mail.outbox), 1); self.assertTrue(mail.outbox[0].alternatives)
