import logging, threading
from django.conf import settings
from django.contrib.auth.signals import user_logged_in
from django.core.cache import cache
from django.dispatch import receiver
from . import notifications

log = logging.getLogger(__name__)
DEDUPE_SECONDS = 5

@receiver(user_logged_in, dispatch_uid="cinebook_login_email")      # fires only after Django has authenticated the user successfully
def login_email(sender, request, user, **kwargs):
    try:
        if not settings.LOGIN_EMAIL_ENABLED or not getattr(user, "email", ""):
            return
        if request is not None and getattr(request, "_skip_login_email", False):
            return                                                   # e.g. automatic login right after registration
        if not cache.add(f"login-email:{user.pk}", 1, DEDUPE_SECONDS):
            return                                                   # same login signalled twice -> one e-mail
        name, email = user.first_name or user.get_username(), user.email
        if settings.LOGIN_EMAIL_ASYNC:
            threading.Thread(target=notifications.send_login_email, args=(name, email), daemon=True).start()
        else:
            notifications.send_login_email(name, email)
    except Exception:
        log.exception("Login e-mail hook failed (login continues)")
