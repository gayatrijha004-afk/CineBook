"""Real-movie catalogue, TMDB poster matching/import (HTTP is mocked – no network needed) and replacement of the old demo movies."""
import io, tempfile
from datetime import timedelta
from unittest import mock
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from booking import catalog, tmdb
from booking.models import *

def out(): return io.StringIO()

class CatalogData(TestCase):
    def test_catalogue_is_complete_and_consistent(self):
        C = catalog.CATALOG; self.assertGreaterEqual(len(C), 70)
        self.assertEqual(len({(e.title, e.lang) for e in C}), len(C))                          # no duplicates
        for code in catalog.LANGS: self.assertGreaterEqual(sum(e.lang == code for e in C), 8 if code != "ml" and code != "kn" else 7, code)
        self.assertLess(min(e.year for e in C), 1980); self.assertGreaterEqual(max(e.year for e in C), 2024)    # old and new
        certs = {c for c, _ in Movie.CERT}
        for e in C:
            self.assertIn(e.cert, certs, e.title); self.assertTrue(80 <= e.runtime <= 230, e.title); self.assertTrue(set(e.genres) <= set(catalog.GENRES), e.title)
            self.assertEqual(int(e.date[:4]) in (e.year, e.year + 1), True, e.title)
        for must in ("Jawan", "Sairat", "RRR", "KGF: Chapter 2", "Drishyam", "Oppenheimer", "Kantara", "Sholay"): self.assertIn(must, {e.title for e in C})
        self.assertFalse({e.title for e in C} & set(catalog.OLD_DEMO_TITLES))

class Matching(TestCase):
    R = dict(original_language="hi", release_date="2023-09-07", poster_path="/p.jpg", popularity=50)
    def test_accepts_only_when_language_year_and_title_agree(self):
        e = ("Jawan", "hi", 2023); ok = dict(self.R, id=1, title="Jawan", original_title="Jawan")
        self.assertEqual(tmdb.best_match(e, [ok])["id"], 1)
        self.assertIsNone(tmdb.best_match(e, [dict(ok, original_language="en")]))                  # wrong language
        self.assertIsNone(tmdb.best_match(e, [dict(ok, release_date="2019-01-01")]))                # wrong year
        self.assertIsNone(tmdb.best_match(e, [dict(ok, poster_path=None)]))                         # no poster available
        self.assertIsNone(tmdb.best_match(e, [dict(ok, title="Jawani", original_title="Jawani")]))  # different film
        self.assertEqual(tmdb.best_match(e, [dict(ok, id=2, release_date="2024-01-01")])["id"], 2)  # +-1 year tolerated
        self.assertIsNone(tmdb.best_match(e, []))
    def test_prefers_the_most_popular_valid_candidate_and_handles_subtitles(self):
        a, b = dict(self.R, id=1, title="Stree 2: Sarkate Ka Aatank", original_title="Stree 2", popularity=10, release_date="2024-08-15"), dict(self.R, id=2, title="Stree 2: Sarkate Ka Aatank", popularity=90, release_date="2024-08-15")
        self.assertEqual(tmdb.best_match(("Stree 2", "hi", 2024), [a, b])["id"], 2)
        self.assertEqual(tmdb.best_match(("KGF: Chapter 2", "kn", 2022), [dict(self.R, id=3, original_language="kn", title="K.G.F: Chapter 2", release_date="2022-04-14")])["id"], 3)
        self.assertEqual(tmdb.best_match(("Salaar: Part 1 – Ceasefire", "te", 2023), [dict(self.R, id=4, original_language="te", title="Salaar: Part 1 - Ceasefire", release_date="2023-12-22")])["id"], 4)

FAKE = dict(id=1111, title="Jawan", original_title="Jawan", original_language="hi", release_date="2023-09-07", poster_path="/jawan.jpg", backdrop_path="/jawan_bd.jpg", popularity=90)
def fake_json(path, **p):
    if path == "/search/movie":
        return {"results": [FAKE] if p["query"] == "Jawan" else [dict(FAKE, id=9, title=p["query"], original_title=p["query"], original_language="en")]}   # decoy in another language
    if path == "/movie/1111":
        return dict(FAKE, overview="Official overview.", runtime=169, vote_average=7.0, vote_count=5000, genres=[{"name": "Action"}, {"name": "Science Fiction"}],
                    credits={"crew": [{"job": "Director", "name": "Atlee"}, {"job": "Writer", "name": "X"}], "cast": [{"name": f"Actor {i}"} for i in range(12)]},
                    videos={"results": [{"site": "YouTube", "type": "Trailer", "key": "abc123XYZ_-", "official": True, "published_at": "2023-07-10"}, {"site": "Vimeo", "type": "Trailer", "key": "zzz"}]},
                    release_dates={"results": [{"iso_3166_1": "IN", "release_dates": [{"type": 3, "release_date": "2023-09-07T00:00:00.000Z", "certification": "UA 16+"}]}]})
    if path == "/discover/movie":
        return {"results": [dict(id=777, title="Future Film", original_language="hi", release_date=(timezone.localdate() + timedelta(days=40)).isoformat(), poster_path="/f.jpg")]}
    raise AssertionError(path)
def fake_details_future(i):
    return dict(id=777, title="Future Film", overview="Soon.", runtime=130, release_date=(timezone.localdate() + timedelta(days=40)).isoformat(), poster_path="/f.jpg", genres=[{"name": "Drama"}], credits={}, videos={}, release_dates={})

@override_settings(TMDB_API_KEY="test-key", TMDB_READ_TOKEN="", MEDIA_ROOT=tempfile.mkdtemp())
class Importer(TestCase):
    def run_cmd(self, *args):
        o = out(); call_command("import_tmdb", *args, stdout=o, stderr=out()); return o.getvalue()
    def test_imports_exact_poster_and_details(self):
        with mock.patch("booking.tmdb.http_get_json", side_effect=fake_json), mock.patch("booking.tmdb.http_get_bytes", return_value=b"IMG") as dl:
            text = self.run_cmd("--only", "Jawan"); m = Movie.objects.get(title="Jawan")
            self.assertEqual(m.tmdb_id, 1111); self.assertIn("jawan-1111", m.poster.name); self.assertTrue(m.poster.name.endswith(".jpg")); self.assertIn("OK  Jawan", text)
            self.assertEqual((m.duration_min, m.description, m.youtube_id, m.certification, str(m.release_date)), (169, "Official overview.", "abc123XYZ_-", "UA16", "2023-09-07"))
            self.assertEqual(m.director.name, "Atlee"); self.assertEqual(m.cast.count(), 8); self.assertIn("Sci-Fi", [g.name for g in m.genres.all()]); self.assertEqual(m.genres.count(), 2)
            self.assertEqual((m.avg_rating, m.review_count), (3.5, 5000)); self.assertTrue(m.banner.name.endswith("-hero.jpg"))
            calls = dl.call_count; self.run_cmd("--only", "Jawan"); self.assertEqual(dl.call_count, calls)          # second run downloads nothing
    def test_unmatched_movie_is_never_given_a_guessed_poster(self):
        with mock.patch("booking.tmdb.http_get_json", side_effect=fake_json), mock.patch("booking.tmdb.http_get_bytes", return_value=b"IMG") as dl:
            text = self.run_cmd("--only", "Sholay")
        m = Movie.objects.get(title="Sholay"); self.assertFalse(m.poster); self.assertIsNone(m.tmdb_id); self.assertIn("NOT MATCHED  Sholay", text); dl.assert_not_called()
    def test_same_tmdb_id_cannot_be_attached_to_two_movies(self):
        catalog.ensure_movies(); other = Movie.objects.get(title="Pathaan"); other.tmdb_id = 1111; other.save()
        with mock.patch("booking.tmdb.http_get_json", side_effect=fake_json), mock.patch("booking.tmdb.http_get_bytes", return_value=b"IMG"):
            text = self.run_cmd("--only", "Jawan")
        self.assertFalse(Movie.objects.get(title="Jawan").poster); self.assertIn("already used", text)
    def test_upcoming_releases_become_coming_soon(self):
        with mock.patch("booking.tmdb.http_get_json", side_effect=fake_json), mock.patch("booking.tmdb.details", side_effect=fake_details_future), mock.patch("booking.tmdb.http_get_bytes", return_value=b"IMG"):
            self.run_cmd("--only", "zzz-nothing", "--upcoming", "3")
        m = Movie.objects.get(tmdb_id=777); self.assertGreater(m.release_date, timezone.localdate()); self.assertTrue(m.poster); self.assertEqual(m.language.name, "Hindi")
    @override_settings(TMDB_API_KEY="", TMDB_READ_TOKEN="")
    def test_without_a_key_it_explains_and_changes_nothing(self):
        self.assertIn("TMDB_API_KEY is not set", self.run_cmd()); self.assertEqual(Movie.objects.count(), 0)

class RealCatalogueSeed(TestCase):
    @classmethod
    def setUpTestData(cls):
        lang = Language.objects.create(name="Hindi")                                           # old made-up demo data from the earlier version
        cls.old_free = Movie.objects.create(title="Midnight Express", description="x", language=lang, duration_min=100, certification="U", release_date=timezone.localdate(), poster="")
        cls.old_booked = Movie.objects.create(title="Iron Dawn", description="x", language=lang, duration_min=100, certification="U", release_date=timezone.localdate(), poster="posters/demo-9.png")
        sc = Screen.objects.create(theater=Theater.objects.create(name="Old", city="X", address="a"), number=1)
        sh = Show.objects.create(movie=cls.old_booked, screen=sc, start_time=timezone.now() + timedelta(days=1), prices={})
        from django.contrib.auth import get_user_model
        cls.user = get_user_model().objects.create_user("u", "u@x.com", "x")
        Booking.objects.create(user=cls.user, show=sh, status="CONFIRMED", total=100, expires_at=timezone.now())
        call_command("seed_demo", stdout=out())
    def test_real_movies_replace_the_made_up_ones(self):
        titles = set(Movie.objects.values_list("title", flat=True))
        for t in ("Jawan", "Sairat", "RRR", "KGF: Chapter 2", "Drishyam", "Oppenheimer", "Kantara", "Sholay"): self.assertIn(t, titles)
        self.assertNotIn("Midnight Express", titles)                                          # no bookings -> removed
        self.assertIn("Iron Dawn", titles)                                                     # has a booking -> kept, reported
        self.assertEqual(Movie.objects.filter(language__name="Marathi").count(), 10); self.assertEqual(Movie.objects.filter(language__name="Kannada").count(), 8)
    def test_no_fake_artwork_is_created_and_rerun_creates_no_duplicates(self):
        self.assertFalse(Movie.objects.exclude(banner="").exists()); self.assertEqual(Movie.objects.exclude(poster="").exclude(title="Iron Dawn").count(), 0)
        n = Movie.objects.count(); call_command("seed_demo", stdout=out()); self.assertEqual(Movie.objects.count(), n)
        self.assertEqual(Movie.objects.filter(title="Jawan").count(), 1)
    def test_wipe_flag_removes_the_rest_of_the_old_demo(self):
        call_command("seed_demo", "--wipe-demo-bookings", stdout=out()); self.assertFalse(Movie.objects.filter(title="Iron Dawn").exists()); self.assertFalse(Booking.objects.exists())
    def test_pages_show_real_titles_with_a_plain_card_until_posters_are_imported(self):
        h = Client().get("/").content.decode(); self.assertIn("Jawan", h); self.assertIn("nopic", h); self.assertNotIn("hsl(", h.split("<main>")[1])
        self.assertIn("Sairat", Client().get("/movies/?q=Sairat&status=all").content.decode())
        self.assertIn("TMDB", h)
        self.assertEqual(Client().get("/movies/?language=%d" % Language.objects.get(name="Tamil").id).status_code, 200)
    def test_marathi_and_south_films_play_in_their_home_cities(self):
        for city, lang in (("Kalyan", "Marathi"), ("Chennai", "Tamil"), ("Hyderabad", "Telugu"), ("Bengaluru", "Kannada")):
            n = Movie.objects.filter(language__name=lang, shows__start_time__gt=timezone.now(), shows__screen__theater__city=city).distinct().count(); self.assertGreaterEqual(n, 1, f"{lang} in {city}")


from django.core.management.base import CommandError

class Preflight(TestCase):
    """A stale database must give a plain-English instruction, not a traceback."""
    def loader(self, unmigrated=()):
        return mock.Mock(unmigrated_apps=set(unmigrated), graph=mock.Mock(leaf_nodes=lambda: []))
    def test_no_migration_files_means_nothing_to_compare(self):
        from booking.preflight import check_db_ready
        with mock.patch("booking.preflight.MigrationLoader", return_value=self.loader({"booking"})), mock.patch("booking.preflight.call_command") as cc:
            check_db_ready(); cc.assert_not_called()
    def test_model_changes_without_a_migration_tell_the_user_to_run_makemigrations(self):
        from booking.preflight import check_db_ready
        with mock.patch("booking.preflight.MigrationLoader", return_value=self.loader()), mock.patch("booking.preflight.call_command", side_effect=SystemExit(1)):
            with self.assertRaises(CommandError) as cm: check_db_ready()
        self.assertIn("makemigrations booking", str(cm.exception)); self.assertIn("migrate", str(cm.exception))
    def test_unapplied_migrations_tell_the_user_to_run_migrate(self):
        from booking.preflight import check_db_ready
        with mock.patch("booking.preflight.MigrationLoader", return_value=self.loader()), mock.patch("booking.preflight.call_command"), \
             mock.patch("booking.preflight.MigrationExecutor") as ex:
            ex.return_value.migration_plan.return_value = [("booking", "0002")]
            with self.assertRaises(CommandError) as cm: check_db_ready()
        self.assertIn("python manage.py migrate", str(cm.exception))
    def test_up_to_date_database_passes(self):
        from booking.preflight import check_db_ready
        with mock.patch("booking.preflight.MigrationLoader", return_value=self.loader()), mock.patch("booking.preflight.call_command"), mock.patch("booking.preflight.MigrationExecutor") as ex:
            ex.return_value.migration_plan.return_value = []; check_db_ready()
