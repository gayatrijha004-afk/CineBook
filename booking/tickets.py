import hashlib, hmac, io
import qrcode
from django.conf import settings
from django.utils import timezone
from reportlab.lib.colors import HexColor, white
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

NAVY, PINK = HexColor("#0d1030"), HexColor("#f84464")

def sign(ref):
    return hmac.new(settings.SECRET_KEY.encode(), str(ref).encode(), hashlib.sha256).hexdigest()[:20]

def verify_url(ref):
    return f"{settings.SITE_URL}/verify/{ref}/{sign(ref)}/"

def ticket_pdf(b):
    show, m = b.show, b.show.movie
    pay = b.payments.filter(status__in=["SUCCESS", "REFUNDED"]).order_by("-id").first()
    start = timezone.localtime(show.start_time)
    buf = io.BytesIO(); W, H = 190 * mm, 82 * mm
    c = canvas.Canvas(buf, pagesize=(W, H)); c.setTitle("CineBook e-ticket")
    c.setFillColor(NAVY); c.rect(0, H - 16 * mm, W, 16 * mm, stroke=0, fill=1)
    c.setFillColor(white); c.setFont("Helvetica-Bold", 17); c.drawString(8 * mm, H - 11 * mm, "Cine")
    c.setFillColor(PINK); c.drawString(8 * mm + c.stringWidth("Cine", "Helvetica-Bold", 17), H - 11 * mm, "Book")
    c.setFont("Helvetica-Bold", 10); c.drawRightString(W - 8 * mm, H - 10.5 * mm, "E-TICKET")
    c.setFillColor(NAVY); c.rect(8 * mm, 8 * mm, 34 * mm, 50 * mm, stroke=0, fill=1)
    if m.poster:
        try:
            c.drawImage(ImageReader(m.poster.path), 8 * mm, 8 * mm, 34 * mm, 50 * mm, preserveAspectRatio=True, anchor="c")
        except Exception:
            pass
    x, y = 48 * mm, H - 26 * mm
    c.setFillColor(NAVY); c.setFont("Helvetica-Bold", 15); c.drawString(x, y, m.title[:34])
    rows = [(f"{show.screen.theater.name}, {show.screen.theater.city}", "Helvetica", 9.5),
            (f"Screen {show.screen.number}  |  {start:%a, %d %b %Y}  |  {start:%I:%M %p}", "Helvetica-Bold", 10),
            (f"Seats: {b.seat_labels}", "Helvetica-Bold", 11),
            (f"Booking ID: CB-{str(b.ref)[:8].upper()}", "Helvetica", 9),
            (f"Payment ref: {pay.razorpay_payment_id if pay else '-'}", "Helvetica", 9),
            (f"Amount paid: Rs. {b.total:.0f}", "Helvetica-Bold", 10)]
    for text, font, size in rows:
        y -= 8 * mm; c.setFont(font, size); c.drawString(x, y, text[:60])
    qr = qrcode.make(verify_url(b.ref)); qb = io.BytesIO(); qr.save(qb, format="PNG"); qb.seek(0)
    c.drawImage(ImageReader(qb), W - 46 * mm, 16 * mm, 38 * mm, 38 * mm)
    c.setFont("Helvetica", 7); c.setFillColor(HexColor("#6b7280")); c.drawCentredString(W - 27 * mm, 11.5 * mm, "Scan to verify at the cinema")
    c.showPage(); c.save()
    return buf.getvalue()
