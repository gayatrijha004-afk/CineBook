from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

class Command(BaseCommand):
    help = "Give an existing account admin rights (staff + superuser) so it can open the Dashboard and Admin panel"
    def add_arguments(self, p):
        p.add_argument("username")
    def handle(self, *a, username, **k):
        U = get_user_model()
        try:
            u = U.objects.get(username=username)
        except U.DoesNotExist:
            raise CommandError(f"No user named '{username}'. Register first, or run: python manage.py createsuperuser")
        u.is_staff = u.is_superuser = True; u.save(update_fields=["is_staff", "is_superuser"])
        self.stdout.write(self.style.SUCCESS(f"{username} is now an admin. Sign in again and open the ☰ menu: Dashboard and Admin Panel are there."))
