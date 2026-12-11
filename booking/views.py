from .models import Offer
from .services import CouponError, apply_coupon, remove_coupon
from datetime import datetime, timedelta
from django.db.models import Case, Exists, FloatField, IntegerField, Min, OuterRef, When
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast
from . import releases, tmdb
from django.db.models import Count, Q
from django.shortcuts import render
from django.utils import timezone
from .models import Genre, Language, Movie, Theater

def _ctx(request):
    if "city" in request.GET:
        request.session["city"] = request.GET["city"]
    return {"city": request.session.get("city", ""),
            "cities": Theater.objects.order_by("city").values_list("city", flat=True).distinct()}

def _cards(qs):
    return qs.select_related("language").prefetch_related("genres")

def home(request):
    ctx = _ctx(request); now = timezone.now(); city = ctx["city"]
    shows = Q(shows__start_time__gte=now)
    if city:
        shows &= Q(shows__screen__theater__city=city)
    now_showing = _cards(Movie.objects.filter(shows).distinct().order_by("-popularity"))[:12]
    recent_ids = request.session.get("recent", [])
    seen = {m.id: m for m in _cards(Movie.objects.filter(id__in=recent_ids))}
    viewed = [seen[i] for i in recent_ids if i in seen]
    interest = set(recent_ids)                                   # recently viewed + booked movies drive recommendations
    if request.user.is_authenticated:
        interest |= set(Movie.objects.filter(shows__bookings__user=request.user, shows__bookings__status="CONFIRMED").values_list("id", flat=True))
    recommended = []
    if interest:
        gids = list(Genre.objects.filter(movies__id__in=interest).values_list("id", flat=True).distinct())
        lids = list(Movie.objects.filter(id__in=interest).values_list("language_id", flat=True).distinct())
        recommended = list(_cards(Movie.objects.filter(Q(genres__in=gids) | Q(language_id__in=lids)).exclude(id__in=interest)
                                  .distinct().order_by("-avg_rating", "-popularity"))[:12])
    if not recommended:
        recommended = list(_cards(Movie.objects.order_by("-avg_rating", "-popularity"))[:12])
    banners = list(_cards(Movie.objects.exclude(banner="").order_by("-popularity"))[:6]) or list(_cards(Movie.objects.order_by("-popularity"))[:5])
    ctx.update(
        banners=banners,
        now_showing=now_showing, recommended=recommended, viewed=viewed, offer_top=Offer.active().filter(movie__isnull=True).order_by("-value").first(),
        coming_soon=_cards(Movie.objects.filter(release_date__gt=now.date()).order_by("release_date"))[:12],
        trending=_cards(Movie.objects.order_by("-popularity", "-avg_rating"))[:6],
        genres=Genre.objects.annotate(n=Count("movies")).filter(n__gt=0).order_by("-n")[:8],
        theaters=Theater.objects.filter(**({"city": city} if city else {})).annotate(n=Count("screens"))[:6],
        recent=_cards(Movie.objects.order_by("-created_at"))[:6])
    return render(request, "home.html", ctx)

SLOTS = {"morning": Q(start_time__hour__gte=5, start_time__hour__lt=12), "afternoon": Q(start_time__hour__gte=12, start_time__hour__lt=16),
         "evening": Q(start_time__hour__gte=16, start_time__hour__lt=20), "night": Q(start_time__hour__gte=20) | Q(start_time__hour__lt=5)}

def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None

def movie_list(request):
    ctx = _ctx(request); g = request.GET; now = timezone.now(); today = timezone.localdate()
    ints = lambda key: [x for x in g.getlist(key) if x.isdigit()]
    langs, gsel = ints("language"), ints("genre"); certs = [c for c in g.getlist("cert") if c in dict(Movie.CERT)]
    status = g.get("status") if g.get("status") in ("showing", "coming", "new", "all") else "showing"   # default tab: movies you can book now
    qs = _cards(Movie.objects.all())
    if g.get("q"): qs = qs.filter(Q(title__icontains=g["q"]) | Q(cast__name__icontains=g["q"])).distinct()
    if gsel: qs = qs.filter(genres__id__in=gsel).distinct()
    if langs: qs = qs.filter(language_id__in=langs)
    if certs: qs = qs.filter(certification__in=certs)
    if _num(g.get("rating")): qs = qs.filter(avg_rating__gte=_num(g["rating"]))
    if status == "coming": qs = qs.filter(release_date__gt=today)
    elif status == "new": qs = qs.filter(release_date__gte=today - timedelta(days=30), release_date__lte=today)
    # show-based filters (one EXISTS subquery): city, theater, date, show timing, ticket price
    sq = Show.objects.filter(start_time__gte=now, movie=OuterRef("pk")); on = status == "showing"
    if ctx["city"]: sq = sq.filter(screen__theater__city=ctx["city"]); on = True
    if (g.get("theater") or "").isdigit(): sq = sq.filter(screen__theater_id=g["theater"]); on = True
    try:
        sq = sq.filter(start_time__date=datetime.strptime(g["date"], "%Y-%m-%d").date()); on = True
    except (KeyError, ValueError):
        pass
    if g.get("slot") in SLOTS: sq = sq.filter(SLOTS[g["slot"]]); on = True
    if _num(g.get("max_price")): sq = sq.filter(prices__SILVER__lte=_num(g["max_price"])); on = True
    if on and status != "coming": qs = qs.filter(Exists(sq))
    sort = g.get("sort")
    if sort in ("price", "price_desc"):
        qs = qs.annotate(from_price=Min(Cast(KeyTextTransform("SILVER", "shows__prices"), FloatField()), filter=Q(shows__start_time__gte=now)))
        qs = qs.order_by(F("from_price").asc(nulls_last=True) if sort == "price" else F("from_price").desc(nulls_last=True), "-popularity")
    else:
        qs = qs.order_by({"rating": "-avg_rating", "new": "-release_date"}.get(sort, "-popularity"))
    if status in ("coming", "new"): releases.maybe_sync()          # pick up new TMDB releases in the background (at most every few hours)
    movies = list(qs)                                              # ALL matching movies on one page – no user-facing pagination
    params = g.copy(); params.pop("page", None)
    theaters = Theater.objects.filter(**({"city": ctx["city"]} if ctx["city"] else {})).order_by("name")
    ctx.update(page=movies, count=len(movies), genres=Genre.objects.order_by("name"), languages=Language.objects.order_by("name"), qs=params.urlencode(),
               theaters=theaters, certs=Movie.CERT, ratings=["3", "3.5", "4", "4.5"], status=status,
               sel_language=g.getlist("language"), sel_genre=g.getlist("genre"), sel_cert=certs,
               slots=[("morning", "Morning"), ("afternoon", "Afternoon"), ("evening", "Evening"), ("night", "Night")],
               prices=[("150", "Up to ₹150"), ("200", "Up to ₹200"), ("300", "Up to ₹300")],
               statuses=[("showing", "Now Showing"), ("coming", "Coming Soon"), ("new", "New Releases"), ("all", "All")])
    return render(request, "movies.html", ctx)


# ---------- Movie details, showtimes, reviews ----------
import re
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST
from .models import Booking, Offer, Review, ReviewReport, Show

def _verified_ids(movie):
    """Users with a confirmed booking for a show of this movie that has already FINISHED (start + duration)."""
    return set(Booking.objects.filter(show__movie=movie, status="CONFIRMED",
               show__start_time__lte=timezone.now() - timedelta(minutes=movie.duration_min)).values_list("user_id", flat=True))


def movie_detail(request, pk):
    ctx = _ctx(request); now = timezone.now()
    movie = get_object_or_404(Movie.objects.select_related("language", "director")
                              .prefetch_related("genres", "cast", "images"), pk=pk)
    Movie.objects.filter(pk=pk).update(popularity=F("popularity") + 1)
    recent = [i for i in request.session.get("recent", []) if i != pk]; request.session["recent"] = ([pk] + recent)[:10]   # recently viewed
    qs = Show.objects.filter(movie=movie, start_time__gte=now).select_related("screen__theater").order_by("start_time")
    if ctx["city"]:
        qs = qs.filter(screen__theater__city=ctx["city"])
    shows = list(qs)
    dates = sorted({timezone.localtime(s.start_time).date() for s in shows})
    sel = next((d for d in dates if d.isoformat() == request.GET.get("date")), dates[0] if dates else None)
    groups = {}
    for s in shows:
        if timezone.localtime(s.start_time).date() == sel:
            s.from_price = min(s.prices.values()) if s.prices else None
            groups.setdefault(s.screen.theater_id, {"theater": s.screen.theater, "shows": []})["shows"].append(s)
    verified = _verified_ids(movie)
    reviews = list(movie.reviews.filter(is_hidden=False).select_related("user").order_by("-created_at")[:20])
    for r in reviews:
        r.verified = r.user_id in verified
    user = request.user
    ctx.update(
        movie=movie, dates=dates, sel=sel, groups=groups.values(), reviews=reviews,
        trailer=movie.youtube_id if re.fullmatch(r"[\w-]{6,20}", movie.youtube_id or "") else "",
        can_review=user.is_authenticated and user.id in verified,
        mine=Review.objects.filter(movie=movie, user=user).first() if user.is_authenticated else None,
        similar=_cards(Movie.objects.exclude(pk=pk).annotate(
            score=Count("genres", filter=Q(genres__in=[x.id for x in movie.genres.all()]), distinct=True)
                  + Case(When(language_id=movie.language_id, then=1), default=0, output_field=IntegerField()))
            .filter(score__gt=0).order_by("-score", "-avg_rating"))[:6])   # shared genres + same language
    return render(request, "movie_detail.html", ctx)

def _back(pk):
    return redirect(reverse("movie_detail", args=[pk]) + "#reviews")

@login_required
@require_POST
def review_submit(request, pk):
    movie = get_object_or_404(Movie, pk=pk)
    if request.user.id not in _verified_ids(movie):
        messages.error(request, "You can review a movie after attending a show you booked.")
        return _back(pk)
    try:
        rating = int(request.POST.get("rating", ""))
    except ValueError:
        rating = 0
    if not 1 <= rating <= 5:
        messages.error(request, "Please choose a rating from 1 to 5.")
        return _back(pk)
    Review.objects.update_or_create(movie=movie, user=request.user,
                                    defaults={"rating": rating, "text": request.POST.get("text", "")[:1000]})
    movie.refresh_rating()
    messages.success(request, "Thanks! Your review is saved.")
    return _back(pk)

@login_required
@require_POST
def review_delete(request, pk):
    r = get_object_or_404(Review, pk=pk, user=request.user)
    movie = r.movie; r.delete(); movie.refresh_rating()
    messages.success(request, "Review deleted.")
    return _back(movie.pk)

@login_required
@require_POST
def review_report(request, pk):
    r = get_object_or_404(Review, pk=pk)
    if r.user_id != request.user.id:
        ReviewReport.objects.get_or_create(review=r, reporter=request.user,
                                           defaults={"reason": request.POST.get("reason", "Inappropriate")[:200]})
        messages.success(request, "Report submitted. Our team will review it.")
    return _back(r.movie_id)

# ---------- Seat selection & booking summary ----------
import json
from django.http import JsonResponse
from .models import ShowSeat
from .services import SeatUnavailable, hold_seats, release_expired_holds

MAX_SEATS = 8

def _state(ss, user, now):
    if ss.status == ShowSeat.BOOKED:
        return "booked"
    if ss.status == ShowSeat.HELD and ss.held_until and ss.held_until > now:
        return "mine" if ss.booking and ss.booking.user_id == user.id else "held"
    return "available"

def _open_show(pk):
    return get_object_or_404(Show.objects.select_related("movie", "screen__theater"), pk=pk, start_time__gt=timezone.now())

@login_required
def seat_map(request, pk):
    show = _open_show(pk); now = timezone.now()
    rows = {}
    for ss in ShowSeat.objects.filter(show=show).select_related("seat", "booking").order_by("seat__row", "seat__number"):
        ss.state = _state(ss, request.user, now)
        rows.setdefault(ss.seat.row, []).append(ss)
    return render(request, "seat_map.html", {**_ctx(request), "show": show, "max_seats": MAX_SEATS,
                  "rows": rows.items(), "prices": show.prices.items()})

@login_required
def seat_status(request, pk):
    now = timezone.now()
    qs = ShowSeat.objects.filter(show_id=pk).select_related("booking")
    return JsonResponse({str(s.id): _state(s, request.user, now) for s in qs})

@login_required
@require_POST
def seat_hold(request, pk):
    show = _open_show(pk)
    try:
        ids = [int(i) for i in json.loads(request.body or "{}").get("seats", [])]
    except (ValueError, TypeError):
        return JsonResponse({"error": "Bad request"}, status=400)
    if not ids or len(ids) > MAX_SEATS:
        return JsonResponse({"error": f"Select 1 to {MAX_SEATS} seats."}, status=400)
    try:
        booking = hold_seats(request.user, show, ids)
    except SeatUnavailable as e:
        return JsonResponse({"error": str(e)}, status=409)
    return JsonResponse({"redirect": reverse("booking_detail", args=[booking.ref])})

@login_required
def booking_detail(request, ref):
    release_expired_holds()
    b = get_object_or_404(Booking.objects.select_related("show__movie", "show__screen__theater"), ref=ref, user=request.user)
    return render(request, "booking.html", {**_ctx(request), "b": b, "payment": b.payments.filter(status__in=["SUCCESS", "REFUNDED"]).order_by("-id").first(),
                  "seats": b.show_seats.select_related("seat").order_by("seat__row", "seat__number"),
                  "offers": list(Offer.active().filter(Q(movie__isnull=True) | Q(movie=b.show.movie)).order_by("-value")[:4])})

# ---------- Payments, cancellation, tickets, history ----------
import hmac as _hmac
from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from .models import Payment
from .services import (PaymentMismatch, cancel_booking, confirm_payment, create_order, extend_hold, gateway_payment_status, razorpay_enabled,
                       refund_payment, verify_checkout_signature, verify_webhook_signature)
import logging
log = logging.getLogger(__name__)
from .tickets import sign, ticket_pdf

def _own_booking(request, ref):
    return get_object_or_404(Booking, ref=ref, user=request.user)

def _refund_or_log(pay, reason):
    """Refund through Razorpay. Returns True if the refund was created; on a gateway error it is logged for the owner to handle manually."""
    try:
        refund_payment(pay, reason); return True
    except Exception:
        log.exception("AUTOMATIC REFUND FAILED for payment %s (%s) - refund it manually in the Razorpay dashboard", pay.razorpay_payment_id, reason)
        return False

@login_required
@require_POST
def pay_create(request, ref):
    release_expired_holds()
    b = _own_booking(request, ref)
    if b.status != "PENDING" or b.expires_at <= timezone.now():
        return JsonResponse({"error": "This hold has expired. Please select seats again."}, status=409)
    if not razorpay_enabled():
        return JsonResponse({"error": "Razorpay keys are missing: set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in .env (see README)."
                             if settings.DEBUG else "Online payments are not available right now. Please try again later."}, status=503)
    try:
        pay = create_order(b)
    except Exception:
        log.exception("Razorpay order could not be created for booking %s", b.pk)
        return JsonResponse({"error": "We could not start the payment. Please try again."}, status=502)
    b = extend_hold(b)                                    # enough time for OTP / UPI approval
    return JsonResponse({"order_id": pay.razorpay_order_id, "amount": int(pay.amount * 100), "key": settings.RAZORPAY_KEY_ID,
                         "email": request.user.email, "name": request.user.get_full_name() or request.user.get_username(),
                         "expires_at": b.expires_at.isoformat()})

@login_required
@require_POST
def pay_verify(request, ref):
    b = _own_booking(request, ref)
    try:
        d = json.loads(request.body or "{}")
    except ValueError:
        return JsonResponse({"error": "Bad request"}, status=400)
    oid, pid, sig = d.get("order_id") or "", d.get("payment_id") or "", d.get("signature") or ""
    pay = b.payments.filter(razorpay_order_id=oid).first()
    if not pay or not pid:
        return JsonResponse({"error": "Unknown payment."}, status=400)
    if not verify_checkout_signature(oid, pid, sig):             # 1) the signature proves the browser really got this payment id from Razorpay's checkout
        return JsonResponse({"error": "Payment verification failed."}, status=400)
    if pay.status != "SUCCESS":
        try:                                                      # 2) ask Razorpay directly: right order, right amount, really paid?
            gstatus = gateway_payment_status(pid, oid, pay.amount)
        except PaymentMismatch:
            log.warning("Payment %s does not match order %s / amount", pid, oid)
            return JsonResponse({"error": "Payment details do not match this booking."}, status=400)
        except Exception:
            log.exception("Could not verify payment %s with Razorpay", pid)
            return JsonResponse({"error": "We could not confirm your payment with Razorpay yet. If money was deducted, your booking is confirmed (or the amount refunded) automatically - check My Bookings in a minute."}, status=502)
        if gstatus == "authorized":                               # bank approved, Razorpay has not captured it yet; the webhook finishes the job
            return JsonResponse({"pending": True, "error": "Your payment is being processed…"}, status=202)
        if gstatus != "captured":
            b.payments.filter(razorpay_order_id=oid, status="CREATED").update(status="FAILED")
            return JsonResponse({"error": "The payment was not completed. You have not been charged; please try again."}, status=400)
    b, needs_refund = confirm_payment(oid, pid)          # idempotent: safe if the webhook got here first
    if needs_refund:
        done = _refund_or_log(pay, "Seats were no longer held" if b.status != "CONFIRMED" else "Duplicate payment for an already paid booking")
        what = "Your hold had expired and the seats were taken" if b.status != "CONFIRMED" else "This booking was already paid"
        messages.error(request, f"{what}, so your payment has been refunded." if done else f"{what}. We could not start the refund automatically - it will be refunded manually; please contact support.")
    else:
        messages.success(request, "Payment successful – your booking is confirmed!")
    return JsonResponse({"redirect": reverse("booking_detail", args=[b.ref])})

@login_required
@require_POST
def pay_failed(request, ref):
    b = _own_booking(request, ref)
    try:
        oid = json.loads(request.body or "{}").get("order_id")
    except ValueError:
        oid = None
    b.payments.filter(razorpay_order_id=oid, status="CREATED").update(status="FAILED")
    return JsonResponse({"ok": True})

@csrf_exempt
@require_POST
def razorpay_webhook(request):
    if not verify_webhook_signature(request.body, request.headers.get("X-Razorpay-Signature", "")):
        return HttpResponse(status=400)
    try:
        ev = json.loads(request.body)
        ent = ev["payload"]["payment"]["entity"]; oid, pid = ent.get("order_id"), ent.get("id")
        if ev.get("event") == "payment.captured":
            order = Payment.objects.get(razorpay_order_id=oid)
            if "amount" in ent and int(ent["amount"]) != int(order.amount * 100):         # never confirm a booking for a different amount than we asked for
                log.warning("Webhook amount mismatch for order %s", oid)
                return HttpResponse(status=200)
            bk, needs_refund = confirm_payment(oid, pid)
            if needs_refund:
                _refund_or_log(order, "Seats were no longer held" if bk.status != "CONFIRMED" else "Duplicate payment for an already paid booking")
        elif ev.get("event") == "payment.failed":
            Payment.objects.filter(razorpay_order_id=oid, status="CREATED").update(status="FAILED")
    except (KeyError, ValueError, Payment.DoesNotExist):
        pass                                              # unknown/irrelevant event: acknowledge so Razorpay stops retrying
    return HttpResponse(status=200)

@login_required
@require_POST
def booking_cancel(request, ref):
    b = _own_booking(request, ref)
    try:
        cancel_booking(b)
        messages.success(request, "Booking cancelled. Your refund has been initiated.")
    except ValueError as e:
        messages.error(request, str(e))
    return redirect("booking_detail", ref=b.ref)

@login_required
def ticket_download(request, ref):
    b = get_object_or_404(Booking.objects.select_related("show__movie", "show__screen__theater"),
                          ref=ref, user=request.user, status="CONFIRMED")
    resp = HttpResponse(ticket_pdf(b), content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="CineBook-{str(b.ref)[:8]}.pdf"'
    return resp

def verify_ticket(request, ref, sig):
    ok = _hmac.compare_digest(sig, sign(ref))
    b = Booking.objects.select_related("show__movie", "show__screen__theater", "user").filter(ref=ref).first() if ok else None
    return render(request, "verify.html", {**_ctx(request), "b": b, "valid": bool(b and b.status == "CONFIRMED")})

@login_required
def my_bookings(request):
    now = timezone.now()
    qs = Booking.objects.filter(user=request.user, status__in=["CONFIRMED", "CANCELLED"]) \
        .select_related("show__movie", "show__screen__theater").order_by("-show__start_time")
    upcoming, past, cancelled = [], [], []
    for b in qs:
        (cancelled if b.status == "CANCELLED" else upcoming if b.show.start_time >= now else past).append(b)
    return render(request, "bookings.html", {**_ctx(request), "upcoming": upcoming, "past": past, "cancelled": cancelled})

# ---------- Accounts ----------
from django.contrib.auth import login
from django.db.models import Sum
from django.utils.http import url_has_allowed_host_and_scheme
from .forms import EmailLoginForm, ProfileForm, RegisterForm
from .models import UserProfile

def register(request):
    if request.user.is_authenticated:
        return redirect("home")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        UserProfile.objects.get_or_create(user=user)
        request._skip_login_email = True            # no "welcome back" mail for the automatic login right after sign-up
        login(request, user)
        from .forms import email_is_real
        from .notifications import send_welcome_email
        sent = email_is_real() and send_welcome_email(user.first_name or user.get_username(), user.email)      # only claim an e-mail when the mail server accepted it
        messages.success(request, f"Welcome to CineBook, {user.first_name}!" + (f" A welcome e-mail is on its way to {user.email}." if sent else ""))
        nxt = request.POST.get("next", "")
        return redirect(nxt if nxt and url_has_allowed_host_and_scheme(nxt, {request.get_host()}) else "home")
    return render(request, "registration/register.html", {"form": form, "next": request.GET.get("next", "")})

@login_required
def profile(request):
    prof, _ = UserProfile.objects.get_or_create(user=request.user)
    form = ProfileForm(request.POST or None, instance=request.user, profile=prof)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile updated.")
        return redirect("profile")
    return render(request, "profile.html", {
        "form": form,
        "reviews": Review.objects.filter(user=request.user).select_related("movie").order_by("-created_at"),
        "stats": Booking.objects.filter(user=request.user, status="CONFIRMED").aggregate(n=Count("id"), spent=Sum("total")),
        "payments": Payment.objects.filter(booking__user=request.user).select_related("booking__show__movie").order_by("-created_at")[:25]})

# ---------- Login throttling (5 failures / 15 min per IP + username) ----------
from django.contrib.auth.views import LoginView
from django.core.cache import cache
LOGIN_LIMIT, LOGIN_WINDOW = 5, 15 * 60

class ThrottledLoginView(LoginView):
    authentication_form = EmailLoginForm
    def _key(self):
        return "loginfail:%s:%s" % (self.request.META.get("REMOTE_ADDR", ""), self.request.POST.get("username", "").strip().lower()[:150])
    def post(self, request, *args, **kwargs):
        if cache.get(self._key(), 0) >= LOGIN_LIMIT:
            # locked: show an empty form and never even check the password
            return self.render_to_response(self.get_context_data(form=self.get_form_class()(request=request), locked=True))
        return super().post(request, *args, **kwargs)
    def form_invalid(self, form):
        key = self._key()
        try:
            cache.incr(key)
        except ValueError:
            cache.set(key, 1, LOGIN_WINDOW)
        return super().form_invalid(form)
    def form_valid(self, form):
        cache.delete(self._key())
        return super().form_valid(form)


# ---------- Forgot password ----------
from django.contrib.auth import views as auth_views
from .forms import email_is_real

class PasswordResetRequestView(auth_views.PasswordResetView):
    """Django's reset view, but it only says "check your email" when the e-mail really went out."""
    def form_valid(self, form):
        resp = super().form_valid(form)                      # sends the mail to the account's registered address (if there is one)
        if form.delivery_failed or not email_is_real():
            form.add_error(None, "E-mail is not set up on this server yet: put EMAIL_HOST_USER and EMAIL_HOST_PASSWORD in .env (see README) and restart."
                           if settings.DEBUG and not email_is_real() else "We could not send the email right now. Please try again in a few minutes.")
            return self.form_invalid(form)
        return resp

# ---------- Offers, Stream, Theatres, coupons ----------
def offers_page(request):
    ctx = _ctx(request)
    ctx["offers"] = Offer.active().select_related("movie").order_by(F("movie_id").asc(nulls_first=True), "-value")
    return render(request, "offers.html", ctx)

def stream_page(request):
    ctx = _ctx(request); today = timezone.localdate()
    releases.maybe_sync()                                           # pick up new TMDB releases in the background (at most every few hours)
    ctx.update(premieres=list(_cards(Movie.objects.filter(release_date__lte=today, release_date__gte=today - timedelta(days=releases.PREMIERE_DAYS)).order_by("-release_date", "-popularity"))),
               coming=list(_cards(Movie.objects.filter(release_date__gt=today).order_by("release_date", "-popularity"))),
               trailers=_cards(Movie.objects.exclude(youtube_id="").order_by("-popularity"))[:12],
               sync=releases.status(), tmdb_on=tmdb.enabled())
    return render(request, "stream.html", ctx)

def theaters_page(request):
    ctx = _ctx(request); now = timezone.now()
    qs = Theater.objects.annotate(screens_n=Count("screens", distinct=True),
                                  movies_n=Count("screens__shows__movie", filter=Q(screens__shows__start_time__gte=now), distinct=True)).order_by("city", "name")
    if ctx["city"]:
        qs = qs.filter(city=ctx["city"])
    groups = {}
    for t in qs:
        groups.setdefault(t.city, []).append(t)
    ctx["groups"] = list(groups.items())
    return render(request, "theaters.html", ctx)

@login_required
@require_POST
def coupon_apply(request, ref):
    b = _own_booking(request, ref)
    try:
        nb = apply_coupon(b.pk, request.user, request.POST.get("code"))
        messages.success(request, f"Coupon {nb.coupon} applied – you save ₹{nb.discount:.0f}!")
    except CouponError as e:
        messages.error(request, str(e))
    return redirect("booking_detail", ref=b.ref)

@login_required
@require_POST
def coupon_remove(request, ref):
    b = _own_booking(request, ref)
    try:
        remove_coupon(b.pk, request.user); messages.success(request, "Coupon removed.")
    except CouponError as e:
        messages.error(request, str(e))
    return redirect("booking_detail", ref=b.ref)
