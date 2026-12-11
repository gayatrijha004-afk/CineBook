import random, uuid
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from booking.models import *

class Command(BaseCommand):
    help = "Bulk-create past shows, users, bookings, payments and refunds for performance testing (run seed_demo first)."
    def add_arguments(self, p):
        p.add_argument("--bookings", type=int, default=100000); p.add_argument("--days", type=int, default=180)
    def handle(self, *a, bookings, days, **k):
        rnd, now, U = random.Random(42), timezone.now(), get_user_model()
        screens, movies = list(Screen.objects.all()), list(Movie.objects.all())
        if not screens or not movies:
            raise CommandError("Run `python manage.py seed_demo` first.")
        have = set(U.objects.filter(username__startswith="demo_").values_list("username", flat=True))
        U.objects.bulk_create([U(username=f"demo_{i}", email=f"demo_{i}@example.com", password="!",
                                 date_joined=now - timedelta(days=rnd.randint(0, days))) for i in range(500) if f"demo_{i}" not in have])
        users = list(U.objects.filter(username__startswith="demo_").values_list("id", flat=True))
        prices = {"SILVER": 200, "GOLD": 280, "PREMIUM": 400}
        past = list(Show.objects.filter(start_time__lt=now - timedelta(hours=12)))
        if len(past) < 100:
            new = [Show(movie=rnd.choice(movies), screen=sc, start_time=(now - timedelta(days=d)).replace(hour=h, minute=0, second=0, microsecond=0), prices=prices)
                   for sc in screens for d in range(1, days + 1) for h in (10, 14, 19)]
            Show.objects.bulk_create(new, batch_size=2000)
            seats = {sc.id: list(sc.seats.all()) for sc in screens}
            rows = []
            for s in new:
                occ = rnd.uniform(.25, .95)
                rows += [ShowSeat(show_id=s.id, seat_id=st.id, price=prices[st.category], status="BOOKED" if rnd.random() < occ else "AVAILABLE") for st in seats[s.screen_id]]
            ShowSeat.objects.bulk_create(rows, batch_size=5000)
            past = new
        for m in (Booking, Payment, Refund):                      # let us backdate created_at
            m._meta.get_field("created_at").auto_now_add = False
        done = 0
        while done < bookings:
            batch = []
            for _ in range(min(5000, bookings - done)):
                sh = rnd.choice(past); created = sh.start_time - timedelta(minutes=rnd.randint(30, 4320)); n = rnd.randint(1, 4)
                batch.append(Booking(user_id=rnd.choice(users), show_id=sh.id, status=rnd.choices(["CONFIRMED", "CANCELLED", "EXPIRED", "FAILED"], [85, 8, 5, 2])[0],
                    total=sum(rnd.choice((200, 280, 400)) for _ in range(n)), seat_labels=", ".join(f"{rnd.choice('ABCDEF')}{rnd.randint(1, 10)}" for _ in range(n)),
                    expires_at=created + timedelta(minutes=2), created_at=created))
            Booking.objects.bulk_create(batch)
            pays = [Payment(booking_id=b.id, razorpay_order_id=f"seed_o_{uuid.uuid4().hex[:24]}", status={"CONFIRMED": "SUCCESS", "CANCELLED": "REFUNDED", "FAILED": "FAILED"}[b.status],
                            razorpay_payment_id=None if b.status == "FAILED" else f"seed_p_{uuid.uuid4().hex[:24]}", amount=b.total, created_at=b.created_at)
                    for b in batch if b.status != "EXPIRED"]
            Payment.objects.bulk_create(pays)
            Refund.objects.bulk_create([Refund(payment_id=p.id, amount=p.amount, reason="Cancelled by user", created_at=p.created_at + timedelta(hours=3)) for p in pays if p.status == "REFUNDED"])
            done += len(batch); self.stdout.write(f"  {done:,}/{bookings:,}")
        self.stdout.write(self.style.SUCCESS(f"Done. Total bookings now: {Booking.objects.count():,}"))
