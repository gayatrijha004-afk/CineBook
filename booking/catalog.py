"""Real-movie catalogue (Bollywood, Hollywood, Marathi, Tamil, Telugu, Malayalam, Kannada).
Only FACTS live here (title, language, year, release date, runtime, genres). Posters are never stored in the code:
`python manage.py import_tmdb` downloads each movie's OFFICIAL poster from TMDB, matched by language + year + title,
and also replaces runtime / release date / overview / cast / trailer with TMDB's data where available."""
from collections import namedtuple
from datetime import date

E = namedtuple("E", "title lang year date runtime genres cert showing pop")
LANGS = {"hi": "Hindi", "en": "English", "mr": "Marathi", "ta": "Tamil", "te": "Telugu", "ml": "Malayalam", "kn": "Kannada"}
GENRES = ["Action", "Adventure", "Animation", "Biography", "Comedy", "Crime", "Drama", "Family", "Fantasy", "History", "Horror", "Musical", "Mystery", "Romance", "Sci-Fi", "Thriller", "War"]
# the earlier made-up demo titles that this catalogue replaces
OLD_DEMO_TITLES = ["Midnight Express", "The Last Orbit", "Chai & Chaos", "Monsoon Letters", "Shadow Protocol", "Iron Dawn", "Family Frames", "Kalyan Calling", "Red Signal",
                   "Sunrise Boulevard", "Paper Lanterns", "Thunder Road", "Night Shift", "Kerala Diaries", "Neon Nights", "The Big Fat Reunion", "Echoes", "Dragon’s Gate", "Dragon's Gate"]

CATALOG = [
    # ---- Bollywood (Hindi) ----
    E("Jawan", "hi", 2023, "2023-09-07", 169, ["Action", "Thriller"], "UA16", True, 98),
    E("Pathaan", "hi", 2023, "2023-01-25", 146, ["Action", "Thriller"], "UA13", True, 94),
    E("Animal", "hi", 2023, "2023-12-01", 201, ["Action", "Crime", "Drama"], "A", True, 93),
    E("Stree 2", "hi", 2024, "2024-08-15", 147, ["Horror", "Comedy"], "UA13", True, 92),
    E("Chhaava", "hi", 2025, "2025-02-14", 161, ["Action", "History", "Drama"], "UA13", True, 91),
    E("Gadar 2", "hi", 2023, "2023-08-11", 170, ["Action", "Drama"], "UA13", True, 80),
    E("Rocky Aur Rani Kii Prem Kahaani", "hi", 2023, "2023-07-28", 168, ["Romance", "Drama", "Comedy"], "UA13", True, 70),
    E("12th Fail", "hi", 2023, "2023-10-27", 147, ["Drama", "Biography"], "U", True, 85),
    E("Laapataa Ladies", "hi", 2024, "2024-03-01", 122, ["Comedy", "Drama"], "U", True, 78),
    E("Dangal", "hi", 2016, "2016-12-23", 161, ["Action", "Drama", "Biography"], "U", True, 88),
    E("3 Idiots", "hi", 2009, "2009-12-25", 170, ["Comedy", "Drama"], "U", True, 87),
    E("PK", "hi", 2014, "2014-12-19", 153, ["Comedy", "Drama", "Sci-Fi"], "UA13", True, 82),
    E("Bajrangi Bhaijaan", "hi", 2015, "2015-07-17", 163, ["Drama", "Comedy"], "U", True, 80),
    E("Zindagi Na Milegi Dobara", "hi", 2011, "2011-07-15", 155, ["Comedy", "Drama", "Adventure"], "UA7", True, 66),
    E("Dilwale Dulhania Le Jayenge", "hi", 1995, "1995-10-20", 189, ["Romance", "Drama"], "U", True, 84),
    E("Sholay", "hi", 1975, "1975-08-15", 204, ["Action", "Adventure", "Comedy"], "UA13", True, 75),
    E("Lagaan", "hi", 2001, "2001-06-15", 224, ["Drama", "Musical", "History"], "U", False, 60),
    E("Mughal-E-Azam", "hi", 1960, "1960-08-05", 197, ["Romance", "History", "Drama"], "U", False, 55),
    # ---- Hollywood (English) ----
    E("Oppenheimer", "en", 2023, "2023-07-21", 180, ["Drama", "Biography", "History"], "UA16", True, 96),
    E("Barbie", "en", 2023, "2023-07-21", 114, ["Comedy", "Fantasy", "Adventure"], "UA13", True, 86),
    E("Avatar: The Way of Water", "en", 2022, "2022-12-16", 192, ["Sci-Fi", "Adventure", "Action"], "UA13", True, 90),
    E("Avengers: Endgame", "en", 2019, "2019-04-26", 181, ["Action", "Sci-Fi", "Adventure"], "UA13", True, 91),
    E("Dune: Part Two", "en", 2024, "2024-03-01", 166, ["Sci-Fi", "Adventure"], "UA13", True, 87),
    E("Inside Out 2", "en", 2024, "2024-06-14", 96, ["Animation", "Family", "Comedy"], "U", True, 79),
    E("Deadpool & Wolverine", "en", 2024, "2024-07-26", 128, ["Action", "Comedy", "Sci-Fi"], "A", True, 89),
    E("Top Gun: Maverick", "en", 2022, "2022-05-27", 131, ["Action", "Drama"], "UA13", True, 78),
    E("Spider-Man: No Way Home", "en", 2021, "2021-12-17", 148, ["Action", "Adventure", "Sci-Fi"], "UA13", True, 85),
    E("Inception", "en", 2010, "2010-07-16", 148, ["Sci-Fi", "Action", "Thriller"], "UA13", True, 83),
    E("Interstellar", "en", 2014, "2014-11-07", 169, ["Sci-Fi", "Adventure", "Drama"], "UA7", True, 84),
    E("The Dark Knight", "en", 2008, "2008-07-18", 152, ["Action", "Crime", "Drama"], "UA13", True, 87),
    E("Titanic", "en", 1997, "1997-12-19", 194, ["Romance", "Drama"], "UA13", True, 77),
    E("Jurassic Park", "en", 1993, "1993-06-11", 127, ["Sci-Fi", "Adventure"], "UA7", False, 62),
    E("The Godfather", "en", 1972, "1972-03-14", 175, ["Crime", "Drama"], "A", False, 60),
    # ---- Marathi ----
    E("Sairat", "mr", 2016, "2016-04-29", 174, ["Romance", "Drama"], "UA13", True, 90),
    E("Natsamrat", "mr", 2016, "2016-01-01", 160, ["Drama"], "UA7", True, 65),
    E("Duniyadari", "mr", 2013, "2013-07-19", 164, ["Romance", "Drama"], "U", True, 68),
    E("Lai Bhaari", "mr", 2014, "2014-07-11", 135, ["Action", "Drama", "Comedy"], "UA13", True, 62),
    E("Ved", "mr", 2022, "2022-12-30", 147, ["Romance", "Drama"], "UA13", True, 74),
    E("Baipan Bhari Deva", "mr", 2023, "2023-06-30", 131, ["Comedy", "Drama", "Family"], "U", True, 76),
    E("Dharmaveer", "mr", 2022, "2022-05-13", 147, ["Biography", "Drama"], "UA7", True, 66),
    E("Pawankhind", "mr", 2022, "2022-02-18", 142, ["History", "Action", "Drama"], "UA7", True, 58),
    E("Fandry", "mr", 2013, "2014-02-14", 105, ["Drama"], "U", False, 50),
    E("Court", "mr", 2014, "2015-04-17", 116, ["Drama"], "UA7", False, 48),
    # ---- Tamil ----
    E("Jailer", "ta", 2023, "2023-08-10", 168, ["Action", "Comedy", "Crime"], "UA16", True, 91),
    E("Leo", "ta", 2023, "2023-10-19", 164, ["Action", "Thriller"], "UA16", True, 88),
    E("Vikram", "ta", 2022, "2022-06-03", 174, ["Action", "Thriller"], "UA16", True, 89),
    E("Master", "ta", 2021, "2021-01-13", 179, ["Action", "Thriller"], "UA13", True, 76),
    E("Ponniyin Selvan: I", "ta", 2022, "2022-09-30", 167, ["Adventure", "History", "Drama"], "UA13", True, 80),
    E("Maharaja", "ta", 2024, "2024-06-14", 141, ["Thriller", "Crime", "Drama"], "UA16", True, 84),
    E("Asuran", "ta", 2019, "2019-10-04", 141, ["Action", "Drama"], "UA16", True, 70),
    E("Kaithi", "ta", 2019, "2019-10-25", 145, ["Action", "Thriller"], "UA13", True, 78),
    E("96", "ta", 2018, "2018-10-04", 158, ["Romance", "Drama"], "U", True, 69),
    E("Enthiran", "ta", 2010, "2010-10-01", 155, ["Sci-Fi", "Action", "Romance"], "UA7", True, 72),
    E("Vikram Vedha", "ta", 2017, "2017-07-21", 147, ["Action", "Thriller", "Crime"], "UA16", True, 66),
    # ---- Telugu ----
    E("Baahubali: The Beginning", "te", 2015, "2015-07-10", 159, ["Action", "Adventure", "Drama"], "UA13", True, 90),
    E("Baahubali 2: The Conclusion", "te", 2017, "2017-04-28", 167, ["Action", "Adventure", "Drama"], "UA13", True, 93),
    E("RRR", "te", 2022, "2022-03-25", 182, ["Action", "Drama", "History"], "UA13", True, 94),
    E("Pushpa: The Rise", "te", 2021, "2021-12-17", 179, ["Action", "Crime", "Drama"], "UA16", True, 86),
    E("Pushpa 2: The Rule", "te", 2024, "2024-12-05", 200, ["Action", "Crime", "Thriller"], "UA16", True, 95),
    E("Kalki 2898 AD", "te", 2024, "2024-06-27", 181, ["Sci-Fi", "Action", "Fantasy"], "UA13", True, 92),
    E("Salaar: Part 1 – Ceasefire", "te", 2023, "2023-12-22", 175, ["Action", "Crime", "Thriller"], "A", True, 83),
    E("Magadheera", "te", 2009, "2009-07-31", 166, ["Action", "Fantasy", "Romance"], "UA13", True, 70),
    E("Arjun Reddy", "te", 2017, "2017-08-25", 182, ["Romance", "Drama"], "A", True, 71),
    E("Sita Ramam", "te", 2022, "2022-08-05", 163, ["Romance", "Drama", "History"], "UA13", True, 73),
    # ---- Malayalam ----
    E("Drishyam", "ml", 2013, "2013-12-19", 160, ["Crime", "Drama", "Thriller"], "UA13", True, 78),
    E("Premam", "ml", 2015, "2015-05-29", 156, ["Romance", "Drama", "Comedy"], "UA13", True, 70),
    E("Manjummel Boys", "ml", 2024, "2024-02-22", 135, ["Thriller", "Drama", "Adventure"], "UA13", True, 86),
    E("Lucifer", "ml", 2019, "2019-03-28", 175, ["Action", "Thriller", "Crime"], "UA16", True, 74),
    E("Bangalore Days", "ml", 2014, "2014-05-30", 171, ["Comedy", "Drama", "Romance"], "UA13", True, 68),
    E("Aavesham", "ml", 2024, "2024-04-11", 158, ["Action", "Comedy", "Crime"], "UA16", True, 80),
    E("Kumbalangi Nights", "ml", 2019, "2019-02-07", 135, ["Drama", "Comedy", "Romance"], "UA13", True, 64),
    E("2018", "ml", 2023, "2023-05-05", 150, ["Drama", "Thriller", "History"], "UA13", True, 77),
    # ---- Kannada ----
    E("KGF: Chapter 1", "kn", 2018, "2018-12-21", 156, ["Action", "Crime", "Drama"], "UA16", True, 88),
    E("KGF: Chapter 2", "kn", 2022, "2022-04-14", 168, ["Action", "Crime", "Drama"], "UA16", True, 92),
    E("Kantara", "kn", 2022, "2022-09-30", 148, ["Action", "Thriller", "Drama"], "UA13", True, 89),
    E("Charlie 777", "kn", 2022, "2022-06-10", 164, ["Adventure", "Comedy", "Drama"], "UA7", True, 72),
    E("Vikrant Rona", "kn", 2022, "2022-07-28", 147, ["Action", "Adventure", "Thriller"], "UA13", True, 66),
    E("Sapta Sagaradaache Ello – Side A", "kn", 2023, "2023-09-01", 143, ["Romance", "Drama"], "UA13", True, 64),
    E("Kirik Party", "kn", 2016, "2016-12-30", 160, ["Comedy", "Drama", "Romance"], "UA13", False, 55),
    E("Mungaru Male", "kn", 2006, "2006-12-29", 150, ["Romance", "Drama", "Musical"], "U", False, 50),
]

def ensure_movies():
    """Create (never duplicate) a Movie row for every catalogue entry. Returns [(movie, entry)]."""
    from .models import Genre, Language, Movie
    for n in GENRES: Genre.objects.get_or_create(name=n)
    for n in LANGS.values(): Language.objects.get_or_create(name=n)
    gs, ls, out = {g.name: g for g in Genre.objects.all()}, {l.name: l for l in Language.objects.all()}, []
    for e in CATALOG:
        lang = ls[LANGS[e.lang]]; m = Movie.objects.filter(title=e.title, language=lang).first()
        if not m:
            m = Movie.objects.create(title=e.title, language=lang, duration_min=e.runtime, certification=e.cert, release_date=date.fromisoformat(e.date), poster="",
                                     description=f"{e.title} ({e.year}) – {', '.join(e.genres)} film in {LANGS[e.lang]}.", popularity=e.pop)
            m.genres.set([gs[g] for g in e.genres])
        out.append((m, e))
    return out
