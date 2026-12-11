"""Friendly pre-flight check for the data-loading commands: explains what to run instead of dumping a database traceback."""
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
from django.db.utils import OperationalError

MAKE = ("Your database is out of date with the code (new fields such as the movie banner / poster id were added).\n"
        "Run these two commands first, then run this command again:\n    python manage.py makemigrations booking\n    python manage.py migrate")
MIGRATE = "Your database still needs updating. Run:\n    python manage.py migrate\nthen run this command again."

def check_db_ready():
    try:
        loader = MigrationLoader(connection)
    except OperationalError as e:
        raise CommandError(f"Cannot connect to the database: {e}\nIs PostgreSQL running, and are DB_NAME / DB_USER / DB_PASSWORD in .env correct?")
    if "booking" in loader.unmigrated_apps:          # project has no migration files at all (e.g. the automated tests) – nothing to compare
        return
    try:
        call_command("makemigrations", "booking", check=True, dry_run=True, verbosity=0)
    except SystemExit:
        raise CommandError(MAKE)
    if MigrationExecutor(connection).migration_plan(loader.graph.leaf_nodes()):
        raise CommandError(MIGRATE)
