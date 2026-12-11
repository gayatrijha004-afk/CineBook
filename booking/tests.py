import threading
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone
from .models import *
from .services import hold_seats, SeatUnavailable, release_expired_holds

class ConcurrentHoldTest(TransactionTestCase):
    def setUp(self):
        lang = Language.objects.create(name="Hindi")
        mv = Movie.objects.create(title="T", description="d", language=lang, duration_min=100,
                                  certification="U", release_date=timezone.now().date(), poster="x.jpg")
        sc = Screen.objects.create(theater=Theater.objects.create(name="PVR", city="Thane", address="a"), number=1)
        seat = Seat.objects.create(screen=sc, row="A", number=1)
        self.show = Show.objects.create(movie=mv, screen=sc, start_time=timezone.now()+timedelta(hours=3))
        self.ss = ShowSeat.objects.create(show=self.show, seat=seat, price=200)
        U = get_user_model()
        self.users = [U.objects.create_user(f"u{i}", password="x") for i in range(10)]

    def test_only_one_user_wins(self):
        results, barrier = [], threading.Barrier(10)
        def go(u):
            try:
                barrier.wait(); hold_seats(u, self.show, [self.ss.id]); results.append("ok")
            except SeatUnavailable: results.append("fail")
            finally: connection.close()
        ts = [threading.Thread(target=go, args=(u,)) for u in self.users]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(results.count("ok"), 1)
        self.assertEqual(Booking.objects.filter(status="PENDING").count(), 1)

    def test_expired_hold_is_released(self):
        hold_seats(self.users[0], self.show, [self.ss.id])
        Booking.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(release_expired_holds(), 1)
        hold_seats(self.users[1], self.show, [self.ss.id])

    def test_user_can_change_selection_keeping_own_seat(self):
        hold_seats(self.users[0], self.show, [self.ss.id])
        b2 = hold_seats(self.users[0], self.show, [self.ss.id])   # re-submit same seat: must not fail
        self.assertEqual(Booking.objects.filter(status="PENDING").count(), 1)
        self.assertEqual(Booking.objects.get(status="PENDING").pk, b2.pk)
        with self.assertRaises(SeatUnavailable):
            hold_seats(self.users[1], self.show, [self.ss.id])
