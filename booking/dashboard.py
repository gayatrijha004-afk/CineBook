"""Staff-only business analytics. All numbers come from ORM aggregation (Count/Sum/Avg) in the database."""
import csv
from datetime import datetime, time, timedelta
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import ExtractHour, TruncDay, TruncMonth, TruncWeek
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import Booking, Payment, Refund, Review, ShowSeat

U = get_user_model()
CONF, CANC = Q(status="CONFIRMED"), Q(status="CANCELLED")
TRUNC = {"day": TruncDay, "week": TruncWeek, "month": TruncMonth}
FMT = {"day": "%d %b", "week": "%d %b", "month": "%b %Y"}
num = lambda v: float(v or 0)

def parse_range(request):
    today = timezone.localdate()
    def d(key, default):
        try:
            return datetime.strptime(request.GET[key], "%Y-%m-%d").date()
        except (KeyError, ValueError):
            return default
    end = d("to", today); start = d("from", end - timedelta(days=29))
    if start > end:
        start, end = end, start
    tz = timezone.get_current_timezone()
    lo = timezone.make_aware(datetime.combine(start, time.min), tz)
    hi = timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min), tz)
    return start, end, lo, hi

def top_movies(lo, hi, limit=10):
    return list(Booking.objects.filter(CONF, created_at__gte=lo, created_at__lt=hi).values("show__movie__title")
                .annotate(bookings=Count("id"), revenue=Sum("total")).order_by("-bookings")[:limit])

def theater_stats(lo, hi):
    rev = {r["show__screen__theater__name"]: r for r in Booking.objects.filter(CONF, created_at__gte=lo, created_at__lt=hi)
           .values("show__screen__theater__name").annotate(bookings=Count("id"), revenue=Sum("total"))}
    occ = {r["show__screen__theater__name"]: r for r in ShowSeat.objects.filter(show__start_time__gte=lo, show__start_time__lt=hi)
           .values("show__screen__theater__name").annotate(total=Count("id"), booked=Count("id", filter=Q(status="BOOKED")))}
    rows = []
    for name in set(rev) | set(occ):
        r, o = rev.get(name, {}), occ.get(name, {})
        rows.append({"theater": name, "bookings": r.get("bookings", 0), "revenue": num(r.get("revenue")),
                     "occupancy": round(100 * o["booked"] / o["total"], 1) if o.get("total") else 0.0,
                     "_seats": (o.get("booked", 0), o.get("total", 0))})
    return sorted(rows, key=lambda x: -x["revenue"])

def build(lo, hi, g="day"):
    g = g if g in TRUNC else "day"
    allb = Booking.objects.filter(created_at__gte=lo, created_at__lt=hi)
    t = allb.aggregate(n_all=Count("id"), confirmed=Count("id", filter=CONF), cancelled=Count("id", filter=CANC),
                       revenue=Sum("total", filter=CONF), avg=Avg("total", filter=CONF))
    now = timezone.localtime(); day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    per = Booking.objects.filter(CONF, created_at__gte=day0.replace(month=1, day=1)).aggregate(
        day=Sum("total", filter=Q(created_at__gte=day0)), week=Sum("total", filter=Q(created_at__gte=day0 - timedelta(days=6))),
        month=Sum("total", filter=Q(created_at__gte=day0.replace(day=1))), year=Sum("total"))
    trend = list(allb.annotate(p=TRUNC[g]("created_at")).values("p").annotate(
        rev=Sum("total", filter=CONF), ok=Count("id", filter=CONF), cancelled=Count("id", filter=CANC)).order_by("p"))
    hours = {r["h"]: r["n"] for r in allb.filter(CONF).annotate(h=ExtractHour("created_at")).values("h").annotate(n=Count("id"))}
    movies, theaters = top_movies(lo, hi), theater_stats(lo, hi)
    pay = {r["status"]: r["n"] for r in Payment.objects.filter(created_at__gte=lo, created_at__lt=hi).values("status").annotate(n=Count("id"))}
    ok, bad = pay.get("SUCCESS", 0) + pay.get("REFUNDED", 0), pay.get("FAILED", 0)
    ref = Refund.objects.filter(created_at__gte=lo, created_at__lt=hi).aggregate(n=Count("id"), amount=Sum("amount"))
    joined = list(U.objects.filter(date_joined__gte=lo, date_joined__lt=hi).annotate(p=TruncDay("date_joined"))
                  .values("p").annotate(n=Count("id")).order_by("p"))
    run = U.objects.filter(date_joined__lt=lo).count(); cum = []
    for j in joined:
        run += j["n"]; cum.append(run)
    booked, seats = sum(x["_seats"][0] for x in theaters), sum(x["_seats"][1] for x in theaters)
    cc = t["confirmed"] + t["cancelled"]
    return {
        "g": g, "totals": {"revenue": num(t["revenue"]), "bookings": t["confirmed"], "cancelled": t["cancelled"], "avg": num(t["avg"]),
            "cancel_rate": round(100 * t["cancelled"] / cc, 1) if cc else 0, "new_users": sum(j["n"] for j in joined),
            "total_users": U.objects.count(), "occupancy": round(100 * booked / seats, 1) if seats else 0,
            "pay_rate": round(100 * ok / (ok + bad), 1) if ok + bad else 0, "refunds": ref["n"], "refund_amount": num(ref["amount"])},
        "periods": {k: num(v) for k, v in per.items()},
        "movies": [{"title": m["show__movie__title"], "bookings": m["bookings"], "revenue": num(m["revenue"])} for m in movies],
        "theaters": theaters,
        "charts": {
            "trend": {"labels": [x["p"].strftime(FMT[g]) for x in trend], "revenue": [num(x["rev"]) for x in trend],
                      "bookings": [x["ok"] for x in trend], "cancelled": [x["cancelled"] for x in trend]},
            "hours": {"labels": [f"{h:02d}:00" for h in range(24)], "data": [hours.get(h, 0) for h in range(24)]},
            "movies": {"labels": [m["show__movie__title"] for m in movies], "data": [m["bookings"] for m in movies]},
            "theaters": {"labels": [x["theater"] for x in theaters[:8]], "data": [x["revenue"] for x in theaters[:8]]},
            "payments": {"labels": list(pay), "data": list(pay.values())},
            "users": {"labels": [j["p"].strftime("%d %b") for j in joined], "new": [j["n"] for j in joined], "total": cum}}}

@staff_member_required
def dashboard(request):
    start, end, lo, hi = parse_range(request)
    data = build(lo, hi, request.GET.get("g", "day"))
    today = timezone.localdate()
    presets = [("7 days", today - timedelta(days=6)), ("30 days", today - timedelta(days=29)),
               ("90 days", today - timedelta(days=89)), ("This year", today.replace(month=1, day=1))]
    reports = Review.objects.annotate(n=Count("reports")).filter(n__gt=0, is_hidden=False).select_related("movie", "user").order_by("-n")[:10]
    return render(request, "dashboard.html", {**data, "start": start, "end": end, "today": today, "presets": presets, "reports": reports,
                  "qs": f"from={start}&to={end}"})

@staff_member_required
@require_POST
def review_moderate(request, pk):
    r = get_object_or_404(Review.objects.select_related("movie"), pk=pk)
    if request.POST.get("action") == "hide":
        r.is_hidden = True; r.save(update_fields=["is_hidden"]); r.movie.refresh_rating()
        messages.success(request, "Review hidden and rating recalculated.")
    else:
        r.reports.all().delete(); messages.success(request, "Reports dismissed.")
    return redirect("dashboard")

# ---------- CSV export ----------
class _Echo:
    def write(self, v): return v

def safe(v):
    """Neutralise spreadsheet formula injection (=, +, -, @ at the start of a cell)."""
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s

def _csv(name, header, rows):
    w = csv.writer(_Echo())
    def gen():
        yield w.writerow(header)
        for r in rows:
            yield w.writerow([safe(c) for c in r])
    resp = StreamingHttpResponse(gen(), content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="cinebook-{name}.csv"'
    return resp

@staff_member_required
def export(request, kind):
    start, end, lo, hi = parse_range(request); loc = lambda d: timezone.localtime(d).strftime("%Y-%m-%d %H:%M")
    name = f"{kind}-{start}-to-{end}"
    if kind == "bookings":
        qs = (Booking.objects.filter(created_at__gte=lo, created_at__lt=hi).select_related("user", "show__movie", "show__screen__theater")
              .order_by("created_at").iterator(chunk_size=2000))
        return _csv(name, ["booking_ref", "user", "movie", "theater", "show_time", "seats", "total", "status", "booked_at"],
                    ([b.ref, b.user.username, b.show.movie.title, b.show.screen.theater.name, loc(b.show.start_time),
                      b.seat_labels, b.total, b.status, loc(b.created_at)] for b in qs))
    if kind == "revenue":
        d = build(lo, hi, "day")["charts"]["trend"]
        return _csv(name, ["date", "revenue", "confirmed_bookings", "cancelled_bookings"], zip(d["labels"], d["revenue"], d["bookings"], d["cancelled"]))
    if kind == "movies":
        return _csv(name, ["movie", "bookings", "revenue"], ([m["show__movie__title"], m["bookings"], m["revenue"]] for m in top_movies(lo, hi, 1000)))
    if kind == "theaters":
        return _csv(name, ["theater", "bookings", "revenue", "occupancy_percent"], ([t["theater"], t["bookings"], t["revenue"], t["occupancy"]] for t in theater_stats(lo, hi)))
    if kind == "users":
        d = build(lo, hi, "day")["charts"]["users"]
        return _csv(name, ["date", "new_users", "total_users"], zip(d["labels"], d["new"], d["total"]))
    if kind == "refunds":
        qs = Refund.objects.filter(created_at__gte=lo, created_at__lt=hi).select_related("payment__booking").order_by("created_at").iterator(chunk_size=2000)
        return _csv(name, ["refunded_at", "booking_ref", "amount", "reason"], ([loc(r.created_at), r.payment.booking.ref, r.amount, r.reason] for r in qs))
    raise Http404
