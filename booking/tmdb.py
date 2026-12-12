"""Tiny TMDB (themoviedb.org) client. Used ONLY to fetch each movie's real details and its OFFICIAL poster / backdrop.
This product uses the TMDB API but is not endorsed or certified by TMDB."""
import difflib, json, re, time, urllib.error, urllib.parse, urllib.request
from django.conf import settings

API, IMG = "https://api.themoviedb.org/3", "https://image.tmdb.org/t/p"
GENRE_MAP = {"Science Fiction": "Sci-Fi", "Music": "Musical"}
CERT_MAP = {"U": "U", "UA": "UA", "A": "A", "S": "A", "UA 7+": "UA7", "U/A 7+": "UA7", "UA7+": "UA7", "7+": "UA7", "UA 13+": "UA13", "U/A 13+": "UA13", "UA13+": "UA13", "13+": "UA13",
            "UA 16+": "UA16", "U/A 16+": "UA16", "UA16+": "UA16", "16+": "UA16", "18+": "A"}

def enabled():
    return bool(settings.TMDB_API_KEY or settings.TMDB_READ_TOKEN)

MAX_TMDB_PAGE = 500          # documented TMDB limit: /discover and list endpoints never return a page above 500

def _credentials():
    """TMDB gives two credentials: the short v3 API key (query parameter) and the long v4 "Read Access Token" (starts with eyJ, Bearer header).
    Users often paste the long token into TMDB_API_KEY, so either value is accepted in either variable."""
    tok = settings.TMDB_READ_TOKEN or (settings.TMDB_API_KEY if settings.TMDB_API_KEY.startswith("eyJ") else "")
    return tok, ("" if tok else settings.TMDB_API_KEY)

def http_get_json(path, **params):
    tok, key = _credentials()
    q, headers = dict(params), {"Accept": "application/json", "User-Agent": "CineBook/1.0"}
    if tok: headers["Authorization"] = "Bearer " + tok
    else: q["api_key"] = key
    req = urllib.request.Request(f"{API}{path}?{urllib.parse.urlencode(q)}", headers=headers)
    for attempt in range(4):                                  # TMDB answers 429 when the rate limit is hit: wait as told, then retry
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(min(int(e.headers.get("Retry-After", "2") or 2), 10)); continue
            raise

def paged(path, max_pages=MAX_TMDB_PAGE, **params):
    """Yield every result of a paginated TMDB endpoint (page 1..total_pages, never beyond TMDB's 500-page limit or `max_pages`)."""
    max_pages = max(1, min(int(max_pages), MAX_TMDB_PAGE)); page, total = 1, 1
    while page <= min(total, max_pages):
        data = http_get_json(path, page=page, **params)
        total = int(data.get("total_pages") or 1)
        yield from data.get("results", [])
        page += 1
        time.sleep(0.03)

def http_get_bytes(url, timeout=30):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "CineBook/1.0"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def norm(s): return re.sub(r"[^a-z0-9]+", "", (s or "").lower().replace("&", "and"))
def _year(c): return int(c["release_date"][:4]) if c.get("release_date") else None

def best_match(entry, results):
    """entry = (title, language_code, year). Accepts a TMDB result ONLY if language, year (Â±1) and title all agree â€“ it never guesses.
    Title rule: exact (ignoring punctuation), or "<title>: subtitle", or (long titles only) a near-identical spelling."""
    title, lang, year = entry; want, best = norm(title), None
    raw = re.escape(re.sub(r"\s+", " ", title.strip().lower()))
    for c in results:
        y = _year(c)
        if c.get("original_language") != lang or not c.get("poster_path") or y is None or abs(y - year) > 1:
            continue
        ok = False
        for t in (c.get("title"), c.get("original_title")):
            n = norm(t)
            if not n: continue
            if n == want or re.match(raw + r"(\W|$)", (t or "").strip().lower()) or (len(want) >= 12 and difflib.SequenceMatcher(None, n, want).ratio() >= 0.92):
                ok = True
        if ok and (best is None or c.get("popularity", 0) > best.get("popularity", 0)):
            best = c
    return best

def find(entry):
    title, lang, year = entry
    for extra in ({"year": year}, {"year": year + 1}, {"year": year - 1}, {}):          # festival films can differ by a year
        hit = best_match(entry, http_get_json("/search/movie", query=title, include_adult="false", **extra).get("results", []))
        if hit: return hit
    return None

def details(tmdb_id):
    return http_get_json(f"/movie/{tmdb_id}", append_to_response="credits,videos,release_dates", language="en-US", include_video_language="en,hi,mr,ta,te,ml,kn,null")

def trailer_key(d):
    v = [x for x in d.get("videos", {}).get("results", []) if x.get("site") == "YouTube" and x.get("type") == "Trailer" and x.get("key")]
    return max(v, key=lambda x: (bool(x.get("official")), x.get("published_at") or ""))["key"] if v else ""

def _india(d):
    return next((r.get("release_dates", []) for r in d.get("release_dates", {}).get("results", []) if r.get("iso_3166_1") == "IN"), [])

def india_cert(d):
    for rd in _india(d):
        c = CERT_MAP.get((rd.get("certification") or "").strip())
        if c: return c
    return ""

def india_release(d):
    dates = sorted(x["release_date"][:10] for x in _india(d) if x.get("type") in (2, 3) and x.get("release_date"))
    return dates[0] if dates else (d.get("release_date") or "")

def genre_names(d): return [GENRE_MAP.get(g["name"], g["name"]) for g in d.get("genres", [])]
def poster_url(path): return f"{IMG}/w500{path}"
def backdrop_url(path): return f"{IMG}/w1280{path}"
