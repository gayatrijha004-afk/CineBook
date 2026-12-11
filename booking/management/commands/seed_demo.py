from datetime import datetime, time as dtime, timedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from django.db.models import ProtectedError
from django.utils import timezone
from booking import catalog
from booking.preflight import check_db_ready
from booking.models import *

CITIES = {"Mumbai": ["CineBook Juhu", "CineBook Andheri"], "Thane": ["CineBook Viviana"], "Kalyan": ["CineBook Kalyan Central"],
          "Navi Mumbai": ["CineBook Vashi"], "Pune": ["CineBook Koregaon Park"], "Delhi": ["CineBook Saket"], "Bengaluru": ["CineBook Indiranagar"],
          "Hyderabad": ["CineBook Banjara Hills"], "Chennai": ["CineBook Anna Nagar"], "Kolkata": ["CineBook Salt Lake"]}
REGION = {"Mumbai": "Marathi", "Thane": "Marathi", "Kalyan": "Marathi", "Navi Mumbai": "Marathi", "Pune": "Marathi", "Hyderabad": "Telugu", "Chennai": "Tamil", "Bengaluru": "Kannada"}
CAT = {"A": "SILVER", "B": "SILVER", "C": "SILVER", "D": "GOLD", "E": "GOLD", "F": "PREMIUM"}
PRICE = {"SILVER": 200, "GOLD": 280, "PREMIUM": 400}

class Command(BaseCommand):
    help = "Load the real-movie catalogue, theaters in 10 cities, upcoming shows and offers (safe to re-run). Posters: run import_tmdb afterwards."
    def add_arguments(self, p):
        p.add_argument("--wipe-demo-bookings", action="store_true", help="also delete test bookings that were made on the OLD made-up demo movies")

    def retire_old_demo(self, wipe):
        olds = [m for m in Movie.objects.filter(title__in=catalog.OLD_DEMO_TITLES, tmdb_id__isnull=True) if not m.poster or m.poster.name.startswith("posters/demo-")]
        if not olds: return
        if wipe:
            bk = Booking.objects.filter(show__movie__in=olds)
            Refund.objects.filter(payment__booking__in=bk).delete(); Payment.objects.filter(booking__in=bk).delete(); bk.delete()
        gone, kept = 0, []
        for m in olds:
            files = [f.name for f in (m.poster, m.banner) if f]
            try: m.delete()
            except ProtectedError: kept.append(m.title); continue
            gone += 1
            for f in files:
                if f.startswith(("posters/demo-", "banners/demo-banner-")): default_storage.delete(f)       # only the old generated art
        self.stdout.write(f"Removed {gone} made-up demo movies.")
        if kept: self.stdout.write(self.style.WARNING(f"Kept {len(kept)} that already have bookings ({', '.join(kept)}). Run  seed_demo --wipe-demo-bookings  to remove them too."))

    def handle(self, *a, **k):
        check_db_ready()
        now, today, tz = timezone.now(), timezone.localdate(), timezone.get_current_timezone()
        self.retire_old_demo(k["wipe_demo_bookings"])
        pairs = catalog.ensure_movies()
        showing = sorted([m for m, e in pairs if e.showing], key=lambda m: -m.popularity)
        n_theater = 0
        for city, names in CITIES.items():
            for name in names:
                th, _ = Theater.objects.get_or_create(name=name, city=city, defaults={"address": f"{name}, {city}"})
                sc, _ = Screen.objects.get_or_create(theater=th, number=1)
                if not sc.seats.exists():
                    Seat.objects.bulk_create([Seat(screen=sc, row=r, number=n, category=CAT[r]) for r in CAT for n in range(1, 11)])
                for r, c in CAT.items(): sc.seats.filter(row=r).update(category=c)
                for c, pr in PRICE.items(): ShowSeat.objects.filter(show__screen=sc, seat__category=c).update(price=pr)
                local = [m for m in showing if m.language.name == REGION.get(city)]          # local-language films first (Marathi in Kalyan, Tamil in Chennai...)
                others = [m for m in showing if m not in local]; off = (n_theater * 7) % len(others); n_theater += 1
                lineup = (local[:4] + others[off:] + others[:off])[:10]
                seats, new_shows = list(sc.seats.all()), []
                for day in range(4):
                    for k2, hr in enumerate((10, 13, 16, 19, 22)):
                        start = timezone.make_aware(datetime.combine(today + timedelta(days=day), dtime(hr)), tz)
                        if start > now and not Show.objects.filter(screen=sc, start_time=start).exists():
                            new_shows.append(Show(movie=lineup[(day * 5 + k2) % len(lineup)], screen=sc, start_time=start, prices=PRICE))
                Show.objects.bulk_create(new_shows)
                ShowSeat.objects.bulk_create([ShowSeat(show_id=s.id, seat_id=seat.id, price=PRICE[seat.category]) for s in new_shows for seat in seats], batch_size=3000)
        end = now + timedelta(days=90); base = dict(valid_from=now - timedelta(days=1), valid_to=end, is_active=True)
        Offer.objects.update_or_create(code="WELCOME100", defaults=dict(title="Welcome offer – flat ₹100 off", description="Get ₹100 off when your tickets total ₹500 or more.", kind="FLAT", value=100, min_amount=500, **base))
        Offer.objects.update_or_create(code="FLAT20", defaults=dict(title="20% off on tickets", description="20% off up to ₹150 on bookings of ₹300 and above.", kind="PERCENT", value=20, max_discount=150, min_amount=300, **base))
        for m in showing[:4]:
            Offer.objects.update_or_create(code=f"CINE{m.id}", defaults=dict(title=f"15% off on {m.title}", description=f"Book {m.title} and save 15% (up to ₹100).", kind="PERCENT", value=15, max_discount=100, movie=m, **base))
        U = get_user_model()
        if settings.DEBUG and not U.objects.filter(is_superuser=True).exists():
            U.objects.create_superuser("admin", "admin@cinebook.local", "Admin@12345")
            self.stdout.write("Demo admin created -> username: admin  password: Admin@12345  (demo only – change it before going live)")
        self.stdout.write(self.style.SUCCESS(f"Catalogue ready: {Movie.objects.count()} movies, {Theater.objects.count()} theaters in {len(CITIES)} cities, "
                                             f"{Show.objects.filter(start_time__gt=now).count()} upcoming shows."))
        self.stdout.write("Next: add TMDB_API_KEY to .env and run  python manage.py import_tmdb --upcoming 14  to download the official posters.")
