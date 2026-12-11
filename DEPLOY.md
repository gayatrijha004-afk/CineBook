# Deploying CineBook
## Option A – Docker (local or any VPS)
    cp .env.example .env     # set SECRET_KEY; keep DEBUG=1 locally
    docker compose up --build
    docker compose exec web python manage.py createsuperuser
    docker compose exec web python manage.py seed_demo
Open http://localhost:8000. (Docker files are provided but I could not run Docker in my build environment – report any error.)
## Option B – any Python host / PaaS
Needs: PostgreSQL, Redis, and three processes.
| Process | Command |
|---|---|
| release (on each deploy) | `python manage.py migrate` |
| web | `gunicorn config.wsgi:application` |
| worker | `celery -A config worker -l info` |
| beat | `celery -A config beat -l info` |
Build: `pip install -r requirements.txt && python manage.py collectstatic --noinput`.
## Production checklist
1. `DEBUG=0`, a long random `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS=https://your-domain` (HTTPS is enforced; cookies become Secure; HSTS on).
2. `DATABASE`: `DB_NAME/USER/PASSWORD/HOST`; take regular backups (`pg_dump`).
3. Real email: set Django SMTP settings (`EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, port/TLS) – otherwise tickets are only printed to the console in DEBUG.
4. Razorpay: put LIVE keys only after testing with test keys; add webhook `https://your-domain/payments/webhook/` (events `payment.captured`, `payment.failed`) and its secret in `RAZORPAY_WEBHOOK_SECRET`. Set `SITE_URL=https://your-domain` so ticket QR codes point to your site.
5. Uploaded posters (`media/`) are served by Django only in DEBUG. In production serve `/media/` from nginx or move to object storage (e.g. S3 via django-storages).
6. Behind a proxy, the login throttle uses `REMOTE_ADDR`; make sure your proxy passes the real client address.
7. Run `python manage.py check --deploy` and `python manage.py test booking` before every release.
## Manual test checklist (things automated tests cannot see)
- Layout on phone width (≈375px), tablet, desktop: home, movie page, seat map, booking summary, dashboard.
- Pay with Razorpay *test* card/UPI; close the popup mid-payment → retry works; let the 2-minute timer expire → seats free up.
- Open the seat map in two browsers: a seat held in one turns "Reserved" in the other within ~3 s.
- Open the ticket PDF, scan the QR with a phone → "Valid ticket" page.
