from celery import shared_task
from django.core.mail import EmailMessage
from . import services
from .models import Booking

@shared_task
def release_expired_holds():
    return services.release_expired_holds()

@shared_task
def sync_tmdb_releases():
    from . import releases, tmdb
    return releases.sync_releases() if tmdb.enabled() else None

@shared_task(bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_backoff_max=600, max_retries=5)
def send_ticket_email(self, booking_id):
    send_ticket_email_now(booking_id)

def send_ticket_email_now(booking_id):
    """Builds and sends the confirmation e-mail with the PDF ticket. Raises if the mail server refuses it."""
    b = Booking.objects.select_related("user", "show__movie").get(pk=booking_id)
    if not b.user.email:
        return
    from .tickets import ticket_pdf
    msg = EmailMessage(f"Your CineBook ticket – {b.show.movie.title}",
                       f"Hi {b.user.first_name or b.user.username},\n\nYour booking is confirmed. Seats: {b.seat_labels}. "
                       "Your ticket is attached – show the QR code at the cinema.\n\nEnjoy the movie!\nCineBook", to=[b.user.email])
    msg.attach(f"CineBook-{str(b.ref)[:8]}.pdf", ticket_pdf(b), "application/pdf")
    msg.send()
