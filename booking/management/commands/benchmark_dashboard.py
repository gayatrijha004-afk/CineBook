import time
from datetime import datetime, time as dtime, timedelta
from django.core.management.base import BaseCommand
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from booking import dashboard
from booking.models import Booking

class Command(BaseCommand):
    help = "Time every dashboard query and print the execution plan of the slowest three."
    def add_arguments(self, p):
        p.add_argument("--days", type=int, default=180)
    def handle(self, *a, days, **k):
        tz, today = timezone.get_current_timezone(), timezone.localdate()
        lo = timezone.make_aware(datetime.combine(today - timedelta(days=days), dtime.min), tz)
        hi = timezone.make_aware(datetime.combine(today + timedelta(days=1), dtime.min), tz)
        with CaptureQueriesContext(connection) as ctx:
            t0 = time.perf_counter(); dashboard.build(lo, hi, "day"); ms = (time.perf_counter() - t0) * 1000
        self.stdout.write(f"{connection.vendor}: {len(ctx)} queries, {ms:.0f} ms total, {Booking.objects.count():,} bookings, {days}-day range")
        prefix = "EXPLAIN (ANALYZE, BUFFERS) " if connection.vendor == "postgresql" else "EXPLAIN QUERY PLAN "
        for q in sorted(ctx.captured_queries, key=lambda q: -float(q["time"]))[:3]:
            self.stdout.write(f"\n-- {float(q['time']) * 1000:.0f} ms: {q['sql'][:150]}...")
            with connection.cursor() as c:
                c.execute(prefix + q["sql"])
                for row in c.fetchall():
                    self.stdout.write("     " + str(row[-1]))
