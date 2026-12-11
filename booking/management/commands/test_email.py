from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError

class Command(BaseCommand):
    help = "Send a test e-mail to check your e-mail settings (usage: python manage.py test_email you@gmail.com)"
    def add_arguments(self, p):
        p.add_argument("to")
    def handle(self, *a, to, **k):
        kind = settings.EMAIL_BACKEND.rsplit(".", 2)[-2]
        self.stdout.write(f"Mail backend: {kind} | server: {settings.EMAIL_HOST}:{settings.EMAIL_PORT} | login: {settings.EMAIL_HOST_USER or '(not set)'}")
        if kind == "console":
            self.stdout.write(self.style.WARNING("Real e-mail is OFF: messages are only printed in this window. Put EMAIL_HOST_USER and EMAIL_HOST_PASSWORD in .env to turn it on."))
        try:
            send_mail("CineBook test e-mail ✔", "If you can read this, CineBook e-mail works.", settings.DEFAULT_FROM_EMAIL, [to],
                      html_message="<h2 style='font-family:Arial'>CineBook e-mail works ✔</h2><p style='font-family:Arial'>Password-reset and login e-mails will reach this address.</p>")
        except Exception as e:
            raise CommandError(f"Sending failed: {e}\nTips: Gmail needs an *App Password* (not your normal password) and 2-step verification; check EMAIL_HOST_USER / EMAIL_HOST_PASSWORD / EMAIL_PORT.")
        self.stdout.write(self.style.SUCCESS(f"Sent to {to}. Check the inbox (and spam)."))
