from django.contrib import admin
from . import models
for m in (models.Genre, models.Language, models.Person, models.Movie, models.MovieImage, models.Theater,
          models.Screen, models.Seat, models.Show, models.Booking, models.ShowSeat, models.Payment,
          models.Refund, models.Review, models.ReviewReport, models.Offer):
    admin.site.register(m)
