from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

U = get_user_model()

def _unique_email(form, exclude=None):
    e = form.cleaned_data["email"].strip().lower()
    qs = U.objects.filter(email__iexact=e)
    if exclude:
        qs = qs.exclude(pk=exclude.pk)
    if qs.exists():
        raise forms.ValidationError("An account with this email already exists.")
    return e

class RegisterForm(UserCreationForm):
    first_name = forms.CharField(max_length=60, label="Full name")
    email = forms.EmailField()
    class Meta(UserCreationForm.Meta):
        model = U
        fields = ("username", "first_name", "email")
    def clean_email(self):
        return _unique_email(self)

class ProfileForm(forms.ModelForm):
    phone = forms.RegexField(r"^\+?\d{7,14}$", required=False, error_messages={"invalid": "Enter 7–14 digits, optionally starting with +."})
    city = forms.CharField(max_length=80, required=False)
    email = forms.EmailField()
    class Meta:
        model = U
        fields = ("first_name", "last_name", "email")
    def __init__(self, *a, profile=None, **k):
        super().__init__(*a, **k)
        self.profile = profile
        self.fields["phone"].initial, self.fields["city"].initial = profile.phone, profile.city
    def clean_email(self):
        return _unique_email(self, exclude=self.instance)
    def save(self, commit=True):
        user = super().save(commit)
        self.profile.phone, self.profile.city = self.cleaned_data["phone"], self.cleaned_data["city"]
        self.profile.save()
        return user


import logging
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm
from django.core.mail import EmailMultiAlternatives
from django.template import loader
log = logging.getLogger(__name__)

class EmailLoginForm(AuthenticationForm):
    """Same Django login form, but the first box accepts the username OR the e-mail address."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.fields["username"].label = "Username or email"
        self.fields["username"].max_length = 254
        self.fields["username"].widget.attrs["maxlength"] = 254

def email_is_real():
    """False when mail only goes to the terminal / a file / nowhere (console, filebased, dummy back-ends) – then nothing reaches an inbox."""
    return settings.EMAIL_BACKEND.rsplit(".", 2)[-2] not in ("console", "filebased", "dummy")

class SafeResetForm(PasswordResetForm):
    """Password-reset e-mail that uses SITE_URL for the link. Django (6.x) swallows mail errors inside PasswordResetForm.send_mail and the old
    "Check your email" page then appeared even though nothing was sent. Here the mail is sent by us, a failure is remembered in
    `delivery_failed` (the view then tells the user the truth) and the page never crashes."""
    delivery_failed = False
    def send_mail(self, subject_template_name, email_template_name, context, from_email, to_email, html_email_template_name=None):
        context["base_url"] = settings.SITE_URL.rstrip("/")
        subject = "".join(loader.render_to_string(subject_template_name, context).splitlines())
        msg = EmailMultiAlternatives(subject, loader.render_to_string(email_template_name, context), from_email, [to_email])
        if html_email_template_name:
            msg.attach_alternative(loader.render_to_string(html_email_template_name, context), "text/html")
        try:
            msg.send(fail_silently=False)
        except Exception:
            self.delivery_failed = True
            log.exception("Password reset e-mail could not be delivered to user id %s", context["user"].pk)      # the reset link/token is never logged
