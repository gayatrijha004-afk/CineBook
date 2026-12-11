import time
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils.text import slugify
from booking import catalog, releases, tmdb
from booking.preflight import check_db_ready
from booking.models import Movie

class Command(BaseCommand):
    help = "Download the OFFICIAL poster, hero image and details of every catalogue movie from TMDB (needs a free TMDB_API_KEY in .env)"
    def add_arguments(self, p):
        p.add_argument("--refresh", action="store_true", help="re-download posters/details even if already imported")
        p.add_argument("--upcoming", type=int, default=0, metavar="N", help="also add about N real upcoming releases (Coming Soon)")
        p.add_argument("--only", help="only titles containing this text")
        p.add_argument("--sync", action="store_true", help="fetch ALL recent premieres and upcoming releases (every TMDB page) – what Premieres / Coming Soon show")

    def handle(self, *args, refresh=False, upcoming=0, only=None, sync=False, **kw):
        if not tmdb.enabled():
            self.stdout.write(self.style.WARNING("TMDB_API_KEY is not set, so NO posters were downloaded.\n  1) Free account: https://www.themoviedb.org/signup   2) Settings > API > request a key"
                                                 "\n  3) put  TMDB_API_KEY=your_key  in .env   4) run:  python manage.py import_tmdb"))
            return
        check_db_ready()
        pairs = [(m, e) for m, e in catalog.ensure_movies() if not only or only.lower() in e.title.lower()]
        done = skipped = missed = 0; backs = {}
        for m, e in pairs:
            if m.tmdb_id and m.poster and m.poster_path and not refresh:
                skipped += 1; continue
            try:
                hit = tmdb.find((e.title, e.lang, e.year))
                if not hit:
                    self.stdout.write(self.style.WARNING(f"NOT MATCHED  {e.title} ({e.year}, {e.lang}) – left without a poster (CineBook never guesses)")); missed += 1; continue
                if Movie.objects.exclude(pk=m.pk).filter(tmdb_id=hit["id"]).exists():
                    self.stdout.write(self.style.WARNING(f"SKIPPED  {e.title}: TMDB #{hit['id']} is already used by another movie")); missed += 1; continue
                d = tmdb.details(hit["id"]); self.apply(m, d); done += 1
                self.stdout.write(f"OK  {e.title} ({e.year})  <- TMDB #{hit['id']}")
                if d.get("backdrop_path"): backs[m.pk] = d["backdrop_path"]
            except Exception as ex:
                self.stderr.write(f"ERROR  {e.title}: {ex}"); missed += 1
            time.sleep(0.05)
        self.hero_images(backs, refresh)
        added = 0
        if upcoming or sync:
            try:
                res = releases.sync_releases(limit=upcoming, download=True, say=self.stdout.write)      # Premieres + Coming Soon, all TMDB pages
                added = res["added"]; self.stdout.write(f"Releases: {res['found']} found on TMDB, {res['added']} added, {res['updated']} poster paths filled in.")
            except Exception as ex:
                self.stderr.write(self.style.ERROR(f"Could not fetch releases from TMDB: {ex}"))
        self.stdout.write(self.style.SUCCESS(f"Done: {done} imported, {skipped} already done, {missed} not matched/failed, {added} upcoming added."))

    def apply(self, m, d):
        releases.apply_details(m, d, download=True)

    def hero_images(self, backs, refresh):
        for m in Movie.objects.filter(pk__in=backs).order_by("-popularity")[:6]:
            if m.banner and not refresh: continue
            try:
                m.banner.save(f"{slugify(m.title)}-{m.tmdb_id}-hero.jpg", ContentFile(tmdb.http_get_bytes(tmdb.backdrop_url(backs[m.pk]))), save=True)
            except Exception as ex:
                self.stderr.write(f"hero image for {m.title}: {ex}")
