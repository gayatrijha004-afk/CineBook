from django.urls import path
from django.contrib.auth import views as auth_views
from . import dashboard, views
from .forms import SafeResetForm
urlpatterns = [
    path("", views.home, name="home"),
    path("accounts/login/", views.ThrottledLoginView.as_view(), name="login"),
    path("accounts/register/", views.register, name="register"),
    path("accounts/profile/", views.profile, name="profile"),
    path("movies/", views.movie_list, name="movies"),
    path("movies/<int:pk>/", views.movie_detail, name="movie_detail"),
    path("movies/<int:pk>/review/", views.review_submit, name="review_submit"),
    path("reviews/<int:pk>/delete/", views.review_delete, name="review_delete"),
    path("reviews/<int:pk>/report/", views.review_report, name="review_report"),
    path("shows/<int:pk>/seats/", views.seat_map, name="seat_map"),
    path("shows/<int:pk>/seats/status/", views.seat_status, name="seat_status"),
    path("shows/<int:pk>/hold/", views.seat_hold, name="seat_hold"),
    path("bookings/", views.my_bookings, name="my_bookings"),
    path("bookings/<uuid:ref>/", views.booking_detail, name="booking_detail"),
    path("bookings/<uuid:ref>/pay/", views.pay_create, name="pay_create"),
    path("bookings/<uuid:ref>/verify/", views.pay_verify, name="pay_verify"),
    path("bookings/<uuid:ref>/failed/", views.pay_failed, name="pay_failed"),
    path("bookings/<uuid:ref>/cancel/", views.booking_cancel, name="booking_cancel"),
    path("bookings/<uuid:ref>/ticket.pdf", views.ticket_download, name="ticket_download"),
    path("verify/<uuid:ref>/<str:sig>/", views.verify_ticket, name="verify_ticket"),
    path("payments/webhook/", views.razorpay_webhook, name="razorpay_webhook"),
    path("offers/", views.offers_page, name="offers"),
    path("stream/", views.stream_page, name="stream"),
    path("theaters/", views.theaters_page, name="theaters"),
    path("bookings/<uuid:ref>/coupon/", views.coupon_apply, name="coupon_apply"),
    path("bookings/<uuid:ref>/coupon/remove/", views.coupon_remove, name="coupon_remove"),
    path("accounts/password_reset/", views.PasswordResetRequestView.as_view(
        form_class=SafeResetForm, email_template_name="registration/password_reset_email.html",
        html_email_template_name="registration/password_reset_email_html.html", subject_template_name="registration/password_reset_subject.txt"), name="password_reset"),
    path("dashboard/", dashboard.dashboard, name="dashboard"),
    path("dashboard/export/<str:kind>.csv", dashboard.export, name="dashboard_export"),
    path("dashboard/reviews/<int:pk>/", dashboard.review_moderate, name="review_moderate"),
]
