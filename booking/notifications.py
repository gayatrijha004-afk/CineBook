"""Login notification e-mail ("Welcome back"). Never raises: a mail problem must not affect the login."""
import logging
from email.message import EmailMessage as PyMessage
from email.policy import SMTP as SMTP_POLICY
from email.mime.image import MIMEImage
from email.utils import formatdate, make_msgid

import django
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

log = logging.getLogger(__name__)
SUBJECT = "Welcome Back to CineBook! 🎬"
LOGO = settings.BASE_DIR / "booking" / "static" / "booking" / "img" / "cinebook-logo.png"

class _Prebuilt(EmailMultiAlternatives):
    """Django 6: sends a MIME message we built with the standard library, so the logo sits in multipart/related."""
    def __init__(self, mime, *args, **kwargs):
        super().__init__(*args, **kwargs); self._mime = mime
    def message(self, *args, **kwargs):
        return self._mime

def _related_mime(text, html, to):
    m = PyMessage(policy=SMTP_POLICY)                                # CRLF line endings: smtplib does not fix them for bytes, and strict mail servers reject bare LF
    m["Subject"], m["From"], m["To"] = SUBJECT, settings.DEFAULT_FROM_EMAIL, to
    m["Date"], m["Message-ID"] = formatdate(localtime=True), make_msgid(domain="cinebook.local")
    m.set_content(text); m.add_alternative(html, subtype="html")
    m.get_payload()[1].add_related(LOGO.read_bytes(), "image", "png", cid="<cinebook-logo>", filename="cinebook-logo.png", disposition="inline")
    return m

def build_login_email(name, email):
    base = settings.SITE_URL.rstrip("/")
    ctx = {"name": name, "home_url": base, "explore_url": base + reverse("movies"), "reset_url": base + reverse("password_reset"),
           "when": timezone.localtime().strftime("%d %b %Y, %I:%M %p"), "year": timezone.localdate().year,
           "tagline": "Discover. Book. Enjoy.", "logo_cid": "cinebook-logo"}
    text, html = render_to_string("emails/login_notification.txt", ctx), render_to_string("emails/login_notification.html", ctx)
    if LOGO.exists() and django.VERSION >= (6, 0):
        msg = _Prebuilt(_related_mime(text, html, email), SUBJECT, text, settings.DEFAULT_FROM_EMAIL, [email])
        msg.attach_alternative(html, "text/html")                    # (kept on the object for inspection; the prebuilt MIME is what is sent)
        return msg
    msg = EmailMultiAlternatives(SUBJECT, text, settings.DEFAULT_FROM_EMAIL, [email])
    msg.attach_alternative(html, "text/html")
    if LOGO.exists():                                                # Django 4/5
        img = MIMEImage(LOGO.read_bytes(), _subtype="png")
        img.add_header("Content-ID", "<cinebook-logo>"); img.add_header("Content-Disposition", "inline", filename="cinebook-logo.png")
        msg.mixed_subtype = "related"; msg.attach(img)
    return msg

def send_login_email(name, email):
    try:
        build_login_email(name, email).send(fail_silently=False)
        return True
    except Exception:
        log.exception("Login notification e-mail could not be delivered (user is still logged in)")
        return False

def send_welcome_email(name, email):
    """Welcome e-mail right after registration. Returns True only if the mail server really accepted it (never raises)."""
    from django.utils.html import escape
    base = settings.SITE_URL.rstrip("/"); url = base + reverse("movies")
    text = (f"Hi {name},\n\nWelcome to CineBook! Your account is ready – you can now book seats at theaters near you.\n\n"
            f"Explore movies: {url}\n\nDiscover. Book. Enjoy.\nCineBook")
    html = ('<div style="font-family:Arial,Helvetica,sans-serif;max-width:560px;margin:auto;border:1px solid #eee;border-radius:12px;overflow:hidden">'
            '<div style="background:#2b3150;padding:22px;text-align:center;font:700 28px Arial;color:#fff">Cine<span style="color:#f84464">Book</span></div>'
            f'<div style="padding:28px"><h2 style="margin:0 0 12px">Welcome, {escape(name)}! 🎬</h2>'
            '<p style="line-height:1.6">Your CineBook account is ready – pick a movie, choose your seats and pay securely.</p>'
            f'<p><a href="{escape(url)}" style="display:inline-block;background:#f84464;color:#fff;padding:12px 26px;border-radius:6px;text-decoration:none;font-weight:700">Explore movies</a></p></div>'
            '<div style="background:#2b3150;color:#ff8da1;text-align:center;padding:14px;font-weight:700">Discover. Book. Enjoy.</div></div>')
    try:
        msg = EmailMultiAlternatives("Welcome to CineBook! 🎬", text, settings.DEFAULT_FROM_EMAIL, [email])
        msg.attach_alternative(html, "text/html")
        msg.send(fail_silently=False)
        return True
    except Exception:
        log.exception("Welcome e-mail could not be delivered (the account was still created)")
        return False
