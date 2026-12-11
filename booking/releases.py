"""Keeps Premieres and Coming Soon filled with REAL movies and their official posters, straight from TMDB.

* Every page of TMDB's results is fetched (internally – visitors never see pagination), up to TMDB's own 500-page limit and a
  configurable cap (settings.TMDB_SYNC_MAX_PAGES per language), with a short pause between calls and automatic back-off on HTTP 429.
* Movies are matched by their TMDB id, so a title can never be paired with another film's poster, and the same film is never added twice.
* Runs from `python manage.py import_tmdb --sync`, from a Celery beat task, and lazily (in a background thread, at most once per
  settings.TMDB_SYNC_INTERVAL seconds) when somebody opens Stream or the Coming Soon list – so new releases appear on their own."""
import logging, threading, time
from datetime import timedelta
from django.conf import settings
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.db import close_old_connections
from django.utils import timezone
from django.utils.text import slugify
from . import catalog, tmdb
from .models import Genre, Language, Movie, Person

log = logging.getLogger(__name__)
PREMIERE_DAYS, AHEAD_DAYS = 45, 300          # Premieres = released in the last 45 days (same window the Stream page uses); Coming Soon = up to 300 days ahead
LOCK, RUNNING, STATUS = "tmdb-sync-lock", "tmdb-sync-running", "tmdb-sync-status"

def _person(name):
    return Person.objects.filter(name=name).first() or Person.objects.create(name=name)

def apply_details(m, d, download=True):
    """Copy TMDB's details onto movie `m` (poster path, official poster file, overview, runtime, cast, trailer ...) and save it."""
    m.tmdb_id = d["id"]
    m.description = d.get("overview") or m.description
    m.duration_min = d.get("runtime") or m.duration_min
    m.release_date = tmdb.india_release(d) or m.release_date
    m.certification = tmdb.india_cert(d) or m.certification
    m.youtube_id = tmdb.trailer_key(d) or m.youtube_id
    if d.get("vote_count") and m.pk is not None and not m.reviews.exists():          # starting rating = TMDB audience score (out of 5), replaced by CineBook reviews
        m.avg_rating, m.review_count = round(d["vote_average"] / 2, 1), d["vote_count"]
    if d.get("poster_path"):
        m.poster_path = d["poster_path"]                                              # posters load from TMDB's CDN with this path
        if download:                                                                  # optional local copy; a failed download must not lose the movie
            try:
                data = tmdb.http_get_bytes(tmdb.poster_url(d["poster_path"]))
                if m.poster: m.poster.delete(save=False)
                m.poster.save(f"{slugify(m.title)}-{d['id']}.jpg", ContentFile(data), save=False)
            except Exception as ex:
                log.warning("Poster file for %s could not be downloaded (%s); the TMDB image URL is used instead", m.title, ex)
    crew, cast = d.get("credits", {}).get("crew", []), d.get("credits", {}).get("cast", [])
    director = next((p["name"] for p in crew if p.get("job") == "Director"), None)
    if director: m.director = _person(director)
    m.save()
    names = tmdb.genre_names(d)
    if names: m.genres.set([Genre.objects.get_or_create(name=n)[0] for n in names])
    if cast: m.cast.set([_person(p["name"]) for p in cast[:8]])
    return m

def _candidates(code, today, max_pages):
    """All TMDB results for one language released in India (or worldwide, as a fallback) between 45 days ago and 300 days ahead."""
    lo, hi = (today - timedelta(days=PREMIERE_DAYS)).isoformat(), (today + timedelta(days=AHEAD_DAYS)).isoformat()
    base = dict(with_original_language=code, sort_by="popularity.desc", include_adult="false")
    regional = dict(base, region="IN", with_release_type="2|3", **{"release_date.gte": lo, "release_date.lte": hi})     # theatrical releases in India
    worldwide = dict(base, **{"primary_release_date.gte": lo, "primary_release_date.lte": hi})
    for params in (regional, worldwide):
        res = list(tmdb.paged("/discover/movie", max_pages, **params))
        if res:
            return res
    return []

def sync_releases(limit=0, max_pages=None, download=False, say=None):
    """Fetch every recent and upcoming release, add the new ones, and fill in missing poster paths of known ones.
    limit = max number of NEW movies to add (0 = no limit); download = also keep a local copy of each poster (posters show from TMDB's CDN either way). Returns {"found", "added", "updated"}."""
    say = say or (lambda msg: None)
    max_pages = max_pages or settings.TMDB_SYNC_MAX_PAGES
    today = timezone.localdate(); found = {}
    for code in catalog.LANGS:
        for r in _candidates(code, today, max_pages):
            if r.get("id") and r.get("poster_path") and r.get("release_date") and not r.get("adult"):      # no poster -> nothing to show, skip it
                found.setdefault(r["id"], r)
    known = {m.tmdb_id: m for m in Movie.objects.filter(tmdb_id__in=list(found))}
    added = updated = 0
    for tid, r in found.items():
        m = known.get(tid)
        if m:
            if m.poster_path != r["poster_path"]:
                m.poster_path = r["poster_path"]; m.save(update_fields=["poster_path"]); updated += 1
            continue
        if limit and added >= limit:
            continue
        try:
            d = tmdb.details(tid)
            code = d.get("original_language") or r.get("original_language")
            if code not in catalog.LANGS:
                continue
            lang = Language.objects.get_or_create(name=catalog.LANGS[code])[0]
            title = d.get("title") or r.get("title") or ""
            m = Movie.objects.filter(title__iexact=title, language=lang, tmdb_id__isnull=True).first()        # a catalogue film that was never matched: adopt it, no duplicate
            if m is None:
                m = Movie.objects.create(title=title, description=d.get("overview") or "", language=lang, duration_min=d.get("runtime") or 120,
                                         certification="UA13", release_date=r["release_date"], poster="", popularity=35)
            apply_details(m, d, download=download)
            m.refresh_from_db(fields=["release_date"])                                  # TMDB dates arrive as text; reload as a real date
            added += 1; say(f"{'PREMIERE' if m.release_date <= today else 'UPCOMING'}  {m.title} ({m.release_date})")
        except Exception as ex:
            log.exception("Could not import TMDB movie %s", tid); say(f"ERROR  TMDB #{tid}: {ex}")
        time.sleep(0.05)
    return {"found": len(found), "added": added, "updated": updated}

# ---------- automatic background refresh ----------
def status():
    s = dict(cache.get(STATUS) or {})
    s["running"] = bool(cache.get(RUNNING))
    return s

def _run():
    cache.set(RUNNING, 1, 1800)
    try:
        res = sync_releases()
        cache.set(STATUS, dict(res, ok=True, at=timezone.now().isoformat()), None)
        log.info("TMDB sync finished: %s", res)
    except Exception as ex:
        log.exception("TMDB sync failed")
        cache.set(STATUS, {"ok": False, "error": type(ex).__name__, "at": timezone.now().isoformat()}, None)
        cache.set(LOCK, 1, 600)                                                       # try again in 10 minutes, not on every page view
    finally:
        cache.delete(RUNNING); close_old_connections()

def maybe_sync():
    """Start a background refresh unless one ran within settings.TMDB_SYNC_INTERVAL. Does nothing without a TMDB key. Never blocks or breaks a page."""
    try:
        if not tmdb.enabled() or not cache.add(LOCK, 1, settings.TMDB_SYNC_INTERVAL):
            return False
        threading.Thread(target=_run, daemon=True, name="tmdb-sync").start()
        return True
    except Exception:
        log.exception("Could not start TMDB sync")
        return False
