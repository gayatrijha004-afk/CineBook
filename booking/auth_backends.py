"""Sign in with the e-mail address OR the username. Everything else (password check, inactive users, permissions) is Django's own ModelBackend."""
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

class EmailOrUsernameBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        U = get_user_model()
        username = username if username is not None else kwargs.get(U.USERNAME_FIELD)
        if username and password is not None and "@" in username:
            matches = list(U.objects.filter(email__iexact=username.strip())[:2])
            if len(matches) == 1:                                   # an e-mail shared by two accounts is ambiguous: refuse rather than guess
                user = matches[0]
                if user.check_password(password) and self.user_can_authenticate(user):
                    return user
                return None
            if matches:
                return None
        return super().authenticate(request, username=username, password=password, **kwargs)
