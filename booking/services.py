"""Concurrency-safe seat holding and idempotent payment confirmation."""
import hmac, hashlib
from datetime import timedelta
from decimal import Decimal
from django.conf import settings
from django.db import transaction
from django.utils import timezone
import logging, threading, uuid
from .models import Booking, Offer, ShowSeat, Payment, Refund
log = logging.getLogger(__name__)

class SeatUnavailable(Exception): pass
class PaymentNotConfigured(Exception): pass
class PaymentMismatch(Exception): pass

def release_expired_holds():
    now = timezone.now()
    with transaction.atomic():
        stale = list(Booking.objects.select_for_update(skip_locked=True)
                     .filter(status=Booking.PENDING, expires_at__lt=now).values_list("id", flat=True))
        ShowSeat.objects.filter(booking_id__in=stale, status=ShowSeat.HELD).update(
            status=ShowSeat.AVAILABLE, booking=None, held_until=None)
        Booking.objects.filter(id__in=stale).update(status=Booking.EXPIRED)
    return len(stale)

def hold_seats(user, show, show_seat_ids):
    """Hold seats for SEAT_HOLD_SECONDS. All-or-nothing; rows locked in id order (no deadlocks)."""
    now = timezone.now()
    ids = set(show_seat_ids)
    with transaction.atomic():
        seats = list(ShowSeat.objects.select_for_update().select_related("seat")
                     .filter(show=show, id__in=ids).order_by("id"))
        if not seats or len(seats) != len(ids):
            raise SeatUnavailable("Invalid seat selection")
        own = set(Booking.objects.filter(user=user, show=show, status=Booking.PENDING).values_list("id", flat=True))
        for s in seats:
            free = (s.status == ShowSeat.AVAILABLE or (s.status == ShowSeat.HELD and s.booking_id in own)
                    or (s.status == ShowSeat.HELD and s.held_until and s.held_until < now))
            if not free:
                raise SeatUnavailable(f"Seat {s.seat.label} is no longer available")
        # User changed their mind: release their previous pending hold on this show.
        old = Booking.objects.filter(user=user, show=show, status=Booking.PENDING)
        ShowSeat.objects.filter(booking__in=old, status=ShowSeat.HELD).update(
            status=ShowSeat.AVAILABLE, booking=None, held_until=None)
        old.update(status=Booking.EXPIRED)
        expires = now + timedelta(seconds=settings.SEAT_HOLD_SECONDS)
        booking = Booking.objects.create(user=user, show=show, expires_at=expires, seat_labels=", ".join(s.seat.label for s in seats),
                                         total=sum((s.price for s in seats), Decimal(0)))
        ShowSeat.objects.filter(id__in=[s.id for s in seats]).update(
            status=ShowSeat.HELD, booking=booking, held_until=expires)
    return booking

def _sig(secret, msg): return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()

def verify_checkout_signature(order_id, payment_id, signature):
    if not settings.RAZORPAY_KEY_SECRET:      # an empty key would make signatures forgeable
        return False
    return hmac.compare_digest(_sig(settings.RAZORPAY_KEY_SECRET, f"{order_id}|{payment_id}".encode()), signature or "")

def verify_webhook_signature(raw_body: bytes, signature: str):
    if not settings.RAZORPAY_WEBHOOK_SECRET:
        return False
    return hmac.compare_digest(_sig(settings.RAZORPAY_WEBHOOK_SECRET, raw_body), signature or "")

def confirm_payment(order_id, payment_id):
    """Call ONLY after signature/webhook verification. Idempotent (checkout callback + webhook both call it).
    Returns (booking, needs_refund)."""
    with transaction.atomic():
        pay = Payment.objects.select_for_update().get(razorpay_order_id=order_id)
        booking = Booking.objects.select_for_update().get(pk=pay.booking_id)
        if pay.status == "SUCCESS":
            return booking, False                    # same payment confirmed twice (checkout callback + webhook): nothing to do
        if booking.status == Booking.CONFIRMED:      # a DIFFERENT payment already paid for this booking (e.g. two checkout windows): this one is a double charge -> caller refunds it
            pay.razorpay_payment_id, pay.status = payment_id, "SUCCESS"
            pay.save(update_fields=["razorpay_payment_id", "status"])
            return booking, True
        seats = list(ShowSeat.objects.select_for_update().filter(booking=booking).order_by("id"))
        pay.razorpay_payment_id, pay.status = payment_id, "SUCCESS"
        pay.save(update_fields=["razorpay_payment_id", "status"])
        if not seats or any(s.status not in (ShowSeat.HELD, ShowSeat.BOOKED) for s in seats):
            booking.status = Booking.FAILED          # hold expired and seats lost -> caller must refund
            booking.save(update_fields=["status"])
            return booking, True
        ShowSeat.objects.filter(booking=booking).update(status=ShowSeat.BOOKED, held_until=None)
        if pay.amount != booking.total:        # paid on an older order (e.g. coupon changed meanwhile): keep the books equal to what was really paid
            booking.discount = max(booking.list_price - pay.amount, Decimal(0)); booking.total = pay.amount
        booking.status = Booking.CONFIRMED
        booking.save(update_fields=["status", "total", "discount"])
        transaction.on_commit(lambda: _queue_ticket_email(booking.pk))
    return booking, False


def _queue_ticket_email(booking_id):
    """Booking confirmation e-mail with the ticket PDF. Celery does it when a worker is running; otherwise (Redis/worker down, local dev) it is sent
    straight from a background thread, so the customer still gets the e-mail and the payment request is never slowed down or broken."""
    def go():
        from .tasks import send_ticket_email, send_ticket_email_now
        try:
            from config.celery import app
            if app.control.ping(timeout=1.0):                    # a Celery worker is alive: let it send (with automatic retries)
                send_ticket_email.delay(booking_id); return
            log.warning("No Celery worker is running - sending the ticket e-mail for booking %s directly", booking_id)
        except Exception:                                        # Redis down etc.
            log.warning("Celery unavailable - sending the ticket e-mail for booking %s directly", booking_id)
        try:
            send_ticket_email_now(booking_id)
        except Exception:
            log.exception("Ticket e-mail for booking %s could not be delivered", booking_id)
    threading.Thread(target=go, daemon=True, name="ticket-mail").start()

def razorpay_enabled():
    return bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET)

def _client():
    import razorpay
    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))

def create_order(booking):
    """Reuse the open order; a failed/cancelled attempt gets a fresh one (payment retry). Always a REAL Razorpay order."""
    if not razorpay_enabled():
        raise PaymentNotConfigured("Razorpay keys are missing")
    pay = booking.payments.filter(status="CREATED").order_by("-id").first()
    if pay:
        return pay
    oid = _client().order.create({"amount": int(booking.total * 100), "currency": "INR",
                                  "receipt": str(booking.ref)[:40], "payment_capture": 1})["id"]
    return Payment.objects.create(booking=booking, razorpay_order_id=oid, amount=booking.total)

def gateway_payment_status(payment_id, order_id, amount):
    """Ask Razorpay itself (server to server) about the payment: it must belong to our order and carry the exact amount.
    Returns Razorpay's status: "captured" (paid), "authorized" (bank approved, capture pending), "failed", "created" ..."""
    p = _client().payment.fetch(payment_id)
    if p.get("order_id") != order_id or int(p.get("amount", -1)) != int(Decimal(amount) * 100) or p.get("currency", "INR") != "INR":
        raise PaymentMismatch(f"payment {payment_id} does not match order {order_id}")
    return p.get("status")

def extend_hold(booking):
    """When the customer clicks Pay, give them SEAT_PAYMENT_SECONDS to finish (OTP / UPI approval takes longer than the 2-minute seat pick).
    Capped so seats can't be held forever by clicking Pay again and again."""
    now = timezone.now()
    with transaction.atomic():
        b = Booking.objects.select_for_update().get(pk=booking.pk)
        if b.status != Booking.PENDING or b.expires_at <= now:
            return b
        cap = b.created_at + timedelta(seconds=settings.SEAT_HOLD_SECONDS + settings.SEAT_PAYMENT_SECONDS)
        new = max(b.expires_at, min(now + timedelta(seconds=settings.SEAT_PAYMENT_SECONDS), cap))
        if new > b.expires_at:
            ShowSeat.objects.filter(booking=b, status=ShowSeat.HELD).update(held_until=new)
            b.expires_at = new; b.save(update_fields=["expires_at"])
    return b

def refund_payment(payment, reason=""):
    with transaction.atomic():
        pay = Payment.objects.select_for_update().get(pk=payment.pk)
        if pay.status == "REFUNDED":
            return None
        if (pay.razorpay_payment_id or "").startswith("sim_"):
            rid = f"sim_rfnd_{uuid.uuid4().hex[:10]}"          # legacy demo payment from the old simulator: no money was ever taken, nothing to refund at the gateway
        else:
            if not razorpay_enabled():
                raise PaymentNotConfigured("Razorpay keys are missing, so the refund cannot be sent")
            rid = _client().payment.refund(pay.razorpay_payment_id, {"amount": int(pay.amount * 100)})["id"]
        pay.status = "REFUNDED"
        pay.save(update_fields=["status"])
        return Refund.objects.create(payment=pay, amount=pay.amount, razorpay_refund_id=rid, reason=reason[:200])

CANCEL_BEFORE = timedelta(hours=2)

def cancel_booking(booking):
    with transaction.atomic():
        b = Booking.objects.select_for_update().select_related("show").get(pk=booking.pk)
        if b.status != Booking.CONFIRMED:
            raise ValueError("Only confirmed bookings can be cancelled.")
        if b.show.start_time - timezone.now() < CANCEL_BEFORE:
            raise ValueError("Cancellation closes 2 hours before the show.")
        ShowSeat.objects.filter(booking=b).update(status=ShowSeat.AVAILABLE, booking=None, held_until=None)
        b.status = Booking.CANCELLED
        b.save(update_fields=["status"])
        pay = b.payments.filter(status="SUCCESS").first()
        if pay:
            try:
                refund_payment(pay, "Cancelled by user")
            except Exception:
                log.exception("Refund for booking %s failed - cancellation rolled back", b.pk)
                raise ValueError("The refund could not be started right now, so the booking was not cancelled. Please try again in a few minutes.")


class CouponError(Exception): pass

def apply_coupon(booking_id, user, code):
    code = (code or "").strip().upper()
    if not code:
        raise CouponError("Enter a coupon code.")
    with transaction.atomic():
        b = Booking.objects.select_for_update().select_related("show").get(pk=booking_id, user=user)
        if b.status != Booking.PENDING or b.expires_at <= timezone.now():
            raise CouponError("Your seat hold has expired – please select seats again.")
        offer = Offer.active().filter(code=code).first()
        if not offer:
            raise CouponError("This coupon code is invalid or has expired.")
        base = b.list_price
        if offer.movie_id and offer.movie_id != b.show.movie_id:
            raise CouponError("This code is only valid for another movie.")
        if base < offer.min_amount:
            raise CouponError(f"Add tickets worth ₹{offer.min_amount:.0f} or more to use this code.")
        if offer.per_user_limit and Booking.objects.filter(user=user, coupon=offer.code, status=Booking.CONFIRMED).count() >= offer.per_user_limit:
            raise CouponError("You have already used this offer.")
        d = offer.discount_for(base)
        b.coupon, b.discount, b.total = offer.code, d, base - d
        b.save(update_fields=["coupon", "discount", "total"])
        b.payments.filter(status="CREATED").update(status="FAILED")      # any open payment order carries the old amount
    return b

def remove_coupon(booking_id, user):
    with transaction.atomic():
        b = Booking.objects.select_for_update().get(pk=booking_id, user=user)
        if b.status != Booking.PENDING:
            raise CouponError("This booking can no longer be changed.")
        b.total, b.discount, b.coupon = b.list_price, Decimal(0), ""
        b.save(update_fields=["total", "discount", "coupon"])
        b.payments.filter(status="CREATED").update(status="FAILED")
    return b
