import uuid
from django.utils import timezone
from datetime import timedelta
from django.conf import settings
from django.db import models
from django.db.models import Avg, Q
U = settings.AUTH_USER_MODEL

class Genre(models.Model):
    name = models.CharField(max_length=50, unique=True)
    def __str__(self): return self.name
class Language(models.Model):
    name = models.CharField(max_length=50, unique=True)
    def __str__(self): return self.name
class Person(models.Model):
    name = models.CharField(max_length=120)
    def __str__(self): return self.name

class Movie(models.Model):
    CERT = [("U","U"),("UA7","U/A 7+"),("UA13","U/A 13+"),("UA16","U/A 16+"),("A","A"),("UA","U/A")]
    title = models.CharField(max_length=200, db_index=True)
    description = models.TextField()
    genres = models.ManyToManyField(Genre, related_name="movies")
    language = models.ForeignKey(Language, on_delete=models.PROTECT)
    cast = models.ManyToManyField(Person, related_name="acted_in", blank=True)
    director = models.ForeignKey(Person, null=True, blank=True, on_delete=models.SET_NULL, related_name="directed")
    duration_min = models.PositiveIntegerField()
    certification = models.CharField(max_length=5, choices=CERT)
    release_date = models.DateField(db_index=True)
    youtube_id = models.CharField(max_length=20, blank=True)  # embed via youtube-nocookie.com only
    poster = models.ImageField(upload_to="posters/")
    banner = models.ImageField(upload_to="banners/", blank=True)   # wide hero image (optional)
    tmdb_id = models.PositiveIntegerField(null=True, blank=True, unique=True)   # TMDB id: guarantees movie <-> poster match
    poster_path = models.CharField(max_length=255, blank=True)   # TMDB poster path ("/abc.jpg"): poster is loaded straight from TMDB's CDN, so it survives refreshes/redeploys
    avg_rating = models.FloatField(default=0)
    review_count = models.PositiveIntegerField(default=0)
    popularity = models.PositiveIntegerField(default=0, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    @property
    def poster_src(self):
        """URL the templates use for the poster: TMDB CDN when we know the TMDB path, else the locally stored file, else "" (-> plain title card)."""
        if self.poster_path:
            return f"https://image.tmdb.org/t/p/w500{self.poster_path}"
        try:
            return self.poster.url if self.poster else ""
        except ValueError:
            return ""
    @property
    def banner_src(self):
        try:
            return self.banner.url if (
                self.banner
                and settings.DEBUG
                and self.banner.storage.exists(self.banner.name)
            ) else ""
        except Exception:
            return ""
    def refresh_rating(self):
        qs = self.reviews.filter(is_hidden=False)
        self.avg_rating = round(qs.aggregate(a=Avg("rating"))["a"] or 0, 1)
        self.review_count = qs.count()
        self.save(update_fields=["avg_rating", "review_count"])
    def __str__(self): return self.title
class MovieImage(models.Model):
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="movie_images/")

class Theater(models.Model):
    name = models.CharField(max_length=150)
    city = models.CharField(max_length=80, db_index=True)
    address = models.TextField()
    def __str__(self): return f"{self.name} ({self.city})"
class Screen(models.Model):
    theater = models.ForeignKey(Theater, on_delete=models.CASCADE, related_name="screens")
    number = models.PositiveSmallIntegerField()
    class Meta: constraints = [models.UniqueConstraint(fields=["theater","number"], name="uniq_screen")]
    def __str__(self): return f"{self.theater.name} - Screen {self.number}"
class Seat(models.Model):
    CATEGORY = [("SILVER","Silver"),("GOLD","Gold"),("PREMIUM","Premium")]
    screen = models.ForeignKey(Screen, on_delete=models.CASCADE, related_name="seats")
    row = models.CharField(max_length=2); number = models.PositiveSmallIntegerField()
    category = models.CharField(max_length=10, choices=CATEGORY, default="SILVER")
    class Meta: constraints = [models.UniqueConstraint(fields=["screen","row","number"], name="uniq_seat")]
    @property
    def label(self): return f"{self.row}{self.number}"

class Show(models.Model):
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="shows")
    screen = models.ForeignKey(Screen, on_delete=models.CASCADE, related_name="shows")
    start_time = models.DateTimeField()
    prices = models.JSONField(default=dict)  # {"SILVER":200,"GOLD":280,"PREMIUM":400}
    class Meta:
        indexes = [models.Index(fields=["movie","start_time"]), models.Index(fields=["start_time"])]

class Booking(models.Model):
    PENDING, CONFIRMED, CANCELLED, EXPIRED, FAILED = "PENDING","CONFIRMED","CANCELLED","EXPIRED","FAILED"
    STATUS = [(s,s.title()) for s in (PENDING,CONFIRMED,CANCELLED,EXPIRED,FAILED)]
    ref = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # encoded in the ticket QR
    user = models.ForeignKey(U, on_delete=models.CASCADE, related_name="bookings")
    show = models.ForeignKey(Show, on_delete=models.PROTECT, related_name="bookings")
    status = models.CharField(max_length=10, choices=STATUS, default=PENDING)
    total = models.DecimalField(max_digits=10, decimal_places=2)
    seat_labels = models.CharField(max_length=120, blank=True)  # snapshot: survives seat release/cancellation
    coupon = models.CharField(max_length=20, blank=True)
    discount = models.DecimalField(max_digits=8, decimal_places=2, default=0)   # `total` is always what the customer pays
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        indexes = [models.Index(fields=["status","created_at"]), models.Index(fields=["user","-created_at"]),
                   models.Index(fields=["show","status"]), models.Index(fields=["created_at"])]
    @property
    def list_price(self):
        return self.total + self.discount

class ShowSeat(models.Model):
    AVAILABLE, HELD, BOOKED = "AVAILABLE","HELD","BOOKED"
    show = models.ForeignKey(Show, on_delete=models.CASCADE, related_name="show_seats")
    seat = models.ForeignKey(Seat, on_delete=models.PROTECT)
    price = models.DecimalField(max_digits=8, decimal_places=2)
    status = models.CharField(max_length=10, default=AVAILABLE)
    booking = models.ForeignKey(Booking, null=True, blank=True, on_delete=models.SET_NULL, related_name="show_seats")
    held_until = models.DateTimeField(null=True, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["show","seat"], name="uniq_show_seat")]
        indexes = [models.Index(fields=["show","status"]), models.Index(fields=["status","held_until"])]

class Payment(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.PROTECT, related_name="payments")
    razorpay_order_id = models.CharField(max_length=64, unique=True)
    razorpay_payment_id = models.CharField(max_length=64, unique=True, null=True, blank=True)  # idempotency key
    status = models.CharField(max_length=10, default="CREATED")  # CREATED/SUCCESS/FAILED/REFUNDED
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta: indexes = [models.Index(fields=["status", "created_at"])]
class Refund(models.Model):
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    razorpay_refund_id = models.CharField(max_length=64, blank=True)
    reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

class Review(models.Model):
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="reviews")
    user = models.ForeignKey(U, on_delete=models.CASCADE)
    rating = models.PositiveSmallIntegerField()
    text = models.TextField(blank=True)
    is_hidden = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["movie","user"], name="one_review_per_user"),
                       models.CheckConstraint(condition=Q(rating__gte=1, rating__lte=5), name="rating_1_5")]
    @property
    def is_verified(self):  # confirmed booking for a show that has already started
        from django.utils import timezone
        return Booking.objects.filter(user=self.user, show__movie=self.movie, status="CONFIRMED",
                                      show__start_time__lte=timezone.now() - timedelta(minutes=self.movie.duration_min)).exists()
class ReviewReport(models.Model):
    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(U, on_delete=models.CASCADE)
    reason = models.CharField(max_length=200)

class UserProfile(models.Model):
    user = models.OneToOneField(U, on_delete=models.CASCADE, related_name="profile")
    phone = models.CharField(max_length=15, blank=True)
    city = models.CharField(max_length=80, blank=True)


class Offer(models.Model):
    """Coupon / promotion. A movie-specific offer also puts a discount ribbon on that movie's poster."""
    PERCENT, FLAT = "PERCENT", "FLAT"
    code = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True)
    kind = models.CharField(max_length=7, choices=[(PERCENT, "Percent off"), (FLAT, "Flat amount off")], default=PERCENT)
    value = models.DecimalField(max_digits=8, decimal_places=2)
    max_discount = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    min_amount = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    movie = models.ForeignKey(Movie, null=True, blank=True, on_delete=models.CASCADE, related_name="offers")
    per_user_limit = models.PositiveSmallIntegerField(default=0, help_text="0 = unlimited")
    valid_from = models.DateTimeField(default=timezone.now)
    valid_to = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    badge = models.CharField(max_length=20, blank=True)

    @classmethod
    def active(cls):
        now = timezone.now()
        return cls.objects.filter(is_active=True, valid_from__lte=now, valid_to__gte=now)

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        if not self.badge:
            self.badge = f"{self.value:g}% OFF" if self.kind == self.PERCENT else f"₹{self.value:g} OFF"
        super().save(*args, **kwargs)

    def discount_for(self, amount):
        from decimal import Decimal, ROUND_HALF_UP
        amount = Decimal(amount)
        d = amount * Decimal(self.value) / 100 if self.kind == self.PERCENT else Decimal(self.value)
        if self.max_discount is not None:
            d = min(d, Decimal(self.max_discount))
        d = min(d, amount - 1)                                   # always leave at least ₹1 to pay
        return max(d, Decimal(0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

    def __str__(self): return f"{self.code} – {self.title}"
