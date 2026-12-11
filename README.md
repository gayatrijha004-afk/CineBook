# CineBook – backend core
## Setup
    python -m venv venv && source venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env        # fill SECRET_KEY, DB_*, RAZORPAY_*
    createdb cinebook
    python manage.py makemigrations booking && python manage.py migrate
    python manage.py createsuperuser && python manage.py runserver
    celery -A config worker -l info     # and: celery -A config beat -l info
## Test (PostgreSQL required; fires 10 simultaneous holds at one seat)
    python manage.py test booking
## Design notes
- Seat holds: `services.hold_seats` — atomic + select_for_update, id-ordered locks, all-or-nothing, 120s expiry.
- Payments: verify HMAC (checkout callback and webhook) then `confirm_payment` (idempotent). Lost seats => needs_refund.
- Ticket QR encodes `Booking.ref` (UUID).
## Dashboard & performance testing
    python manage.py seed_demo
    python manage.py seed_bookings --bookings 100000      # users, past shows, bookings, payments, refunds
    python manage.py benchmark_dashboard                  # timings + EXPLAIN ANALYZE of the 3 slowest queries
Dashboard: /dashboard/ (staff only; sign in via /admin/ with a superuser). CSV exports use the selected date range.
To document an optimisation (before/after), run the benchmark, drop an index in psql (e.g. `DROP INDEX booking_boo_created_<hash>;` — see `\d booking_booking`),
run it again and compare the plans (Seq Scan vs Index/Bitmap Scan) and timings; then recreate the index by re-running `migrate` on a fresh DB.
Seeded data is random and meant only for load testing.
## Folder structure
    config/        settings, urls, celery, wsgi
    booking/       models.py  services.py (seat holds, payments, refunds)  views.py  dashboard.py  tickets.py  tasks.py  forms.py
                   tests.py (threaded concurrency, PostgreSQL)  tests_flow.py (payments, permissions, reviews, accounts)
                   management/commands/ seed_demo, seed_bookings, benchmark_dashboard
    templates/ + booking/static/   CineBook UI (HTML/CSS/JS)
    Dockerfile, docker-compose.yml, DEPLOY.md
## Testing
    python manage.py test booking          # all automated tests
    python manage.py check --deploy        # run with DEBUG=0 and production env vars
See DEPLOY.md for the manual test checklist and deployment steps.
## Real e-mail (login e-mails + forgot-password)
1. Gmail: turn on 2-step verification, then create an **App Password** (Google Account → Security → App passwords).
2. In `.env` set `EMAIL_HOST_USER=you@gmail.com`, `EMAIL_HOST_PASSWORD=<16-letter app password>` and `DEFAULT_FROM_EMAIL=CineBook <you@gmail.com>`. E-mail turns real automatically.
3. Check it: `python manage.py test_email you@gmail.com`. Without credentials, e-mails are only printed in the terminal.
## Admin access
`python manage.py seed_demo` creates a demo admin (DEBUG only): **admin / Admin@12345**. Or promote your own account: `python manage.py make_admin <username>`.
Then open the ☰ menu: **Dashboard** and **Admin Panel** appear for staff.
## Offers
Create offers in the Admin panel (Offers). Customers apply the code on the booking summary page; a movie-specific offer also shows a ribbon on that movie's poster.
## Real movies and official posters
`python manage.py seed_demo` loads ~80 real films (Bollywood, Hollywood, Marathi, Tamil, Telugu, Malayalam, Kannada – old and new) and replaces the earlier made-up demo movies.
Posters are NOT stored in this project (they belong to the studios). To get each film's exact official poster, hero images, cast, trailer and real runtime:
1. Free account at themoviedb.org → Settings → API → request a key (non-commercial use).
2. Put `TMDB_API_KEY=...` in `.env` (the long "Read Access Token" works too), then run `python manage.py import_tmdb --sync`. This fetches EVERY page of TMDB's recent and upcoming Indian releases (internally; visitors see one continuous page) and fills **Premieres** and **Coming Soon** with their official posters. Afterwards the site refreshes them by itself every `TMDB_SYNC_INTERVAL` seconds (and via Celery beat). Posters load straight from TMDB's CDN, so they survive refreshes and redeploys.
   `python manage.py import_tmdb` (no flag) still matches the ~80 catalogue films to their posters.
Matching uses language + year + title and never guesses: a film that cannot be matched is printed as NOT MATCHED and keeps a plain title card.
Please keep the TMDB attribution in the footer. For a public commercial site you need your own poster licences.

## Razorpay payments (test mode first)
1. Create an account at razorpay.com, open the Dashboard and keep the switch on **Test Mode**.
2. Account & Settings > API Keys > Generate Test Key. Put `RAZORPAY_KEY_ID=rzp_test_...` and `RAZORPAY_KEY_SECRET=...` in `.env` (the secret is shown once). Without keys the Pay button shows an error: there is no simulated payment any more.
3. Webhooks (needed for payments that finish late; local testing needs a tunnel such as ngrok): Settings > Webhooks > Add: URL `https://<your-host>/payments/webhook/`, event `payment.captured`, your own secret -> `RAZORPAY_WEBHOOK_SECRET`.
4. Test with Razorpay's test card/UPI details (Dashboard > Test mode docs): no real money moves. The server checks the signature AND asks Razorpay for the payment (amount, order, status `captured`) before confirming.
5. Live mode: complete KYC on the Dashboard, switch to Live Mode, generate Live keys (`rzp_live_...`), replace the three values in `.env`, create a live webhook, set `DEBUG=0` and an https `SITE_URL`.
## E-mail
Fill `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` in `.env` (Gmail App Password or Brevo SMTP key, see `.env.example`), restart, then `python manage.py test_email you@example.com`. Registration (welcome), forgot-password, login notice and the booking ticket all use it. If mail cannot be sent, forgot-password says so instead of pretending.
