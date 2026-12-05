import glob
import os
import re
import shutil
import time
from pathlib import Path

import requests
from rapidfuzz import fuzz
from mutagen import MutagenError
from mutagen.easyid3 import EasyID3
from mutagen.id3 import ID3NoHeaderError

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from music_classifier.bpm_organizer import bpm_folder
from music_classifier.audio import extract_bpm

JUNK = {
    "na",
    "musicbee_library_db",
    "listas de reproducción",
    "musica moderna",
    "soundtrack",
}


def _is_windows_drive_path(path_str):
    """Return True for Windows paths such as ``C:/music`` or ``C:\\music``."""
    return (
        len(path_str) >= 3
        and path_str[0].isalpha()
        and path_str[1] == ":"
        and path_str[2] == "/"
    )


def _is_wsl_mount_path(path_str):
    """Return True for WSL mount paths such as ``/mnt/c/music``."""
    return (
        path_str.startswith("/mnt/")
        and len(path_str) > 6
        and path_str[5].isalpha()
        and path_str[6] == "/"
    )


def _path_candidates(path_str):
    """Return the filesystem paths to try for a command-line path argument.

    A Windows-style path (``C:/music``) also yields its WSL mount form
    (``/mnt/c/music``) and a WSL mount path also yields its Windows form,
    so the same argument works on either platform.
    """
    normalized = str(path_str).replace("\\", "/")
    candidates = [normalized]
    if _is_windows_drive_path(normalized):
        drive = normalized[0].lower()
        candidates.append(f"/mnt/{drive}{normalized[2:]}")
    elif _is_wsl_mount_path(normalized):
        drive = normalized[5].upper()
        candidates.append(f"{drive}:/{normalized[7:]}")
    return candidates


def resolve_library_path(path_str):
    """Resolve a library path passed on the command line.

    Accepts native Windows paths (``C:/music``), native POSIX paths
    (``/home/user/music``), and the WSL mount form (``/mnt/c/music``).
    The first candidate that exists on disk is returned, so the same
    command works whether it runs on Windows or inside WSL.
    """
    for candidate in _path_candidates(path_str):
        resolved = Path(candidate).expanduser().resolve()
        if resolved.exists():
            return resolved

    msg = f"'{path_str}' not found"
    raise FileNotFoundError(msg)


def audio_files(directory):
    """Return every MP3/FLAC under ``directory``, recursively."""
    return (sorted(directory.rglob("*.mp3"))
            + sorted(directory.rglob("*.flac")))


def normalize_artist(name):
    name = name.lower().strip()

    name = re.sub(r"\.(mp3|wav|flac)$", "", name)
    name = re.split(r"\b(?:feat|featuring|ft)\b", name)[0]
    name = name.split(" - ")[0]
    name = re.sub(r"[^\w\s&']", " ", name)
    name = re.sub(r"\s+", " ", name).strip()

    if name in JUNK or not name:
        return None

    return name


MB_HEADERS = {"User-Agent": "MusicClassifier/1.0 (opencode-project)"}


def _mb_request(url, params=None, retries=3):
    """GET a MusicBrainz endpoint, retrying on 5xx transient errors."""
    import requests as _requests
    for attempt in range(retries):
        try:
            resp = _requests.get(url, params=params, headers=MB_HEADERS)
            try:
                status = resp.status_code
            except AttributeError:
                status = 200
            if isinstance(status, int) and status >= 500:
                if attempt < retries - 1:
                    wait = 2 ** (attempt + 1)
                    print(f"    MusicBrainz {status}, retrying in {wait}s...")
                    time.sleep(wait)
                    continue
                resp.raise_for_status()
            resp.raise_for_status()
            return resp.json()
        except _requests.RequestException as e:
            if attempt < retries - 1:
                wait = 2 ** (attempt + 1)
                print(f"    MusicBrainz request error: {e}, retrying in {wait}s...")
                time.sleep(wait)
                continue
            raise
    return None


def _normalize_for_comparison(name):
    name = name.lower().strip()
    name = re.sub(r"[&]", " and ", name)
    name = re.sub(r"[^a-z0-9\s]", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    if name.startswith("the "):
        name = name[4:]
    return name.strip()


def _mb_search_artist(name):
    time.sleep(1)
    url = "https://musicbrainz.org/ws/2/artist/"
    params = {"query": f"artist:{name}", "fmt": "json", "limit": 10}
    data = _mb_request(url, params=params)
    if not data:
        return None

    artists = data.get("artists", [])
    if not artists:
        return None

    target = _normalize_for_comparison(name)
    best = None
    best_score = -1
    for artist in artists:
        artist_name = _normalize_for_comparison(artist.get("name", ""))
        score = fuzz.ratio(target, artist_name)
        if score > best_score:
            best_score = score
            best = artist
    return best


def _mb_artist_tags(mbid):
    time.sleep(1)
    url = f"https://musicbrainz.org/ws/2/artist/{mbid}"
    params = {"inc": "tags", "fmt": "json"}
    data = _mb_request(url, params=params)
    if not data:
        return []
    return data.get("tags", [])


def _mb_search_recordings(artist_name, title):
    """Search official studio-album recordings for ``artist - title``."""
    time.sleep(1)
    url = "https://musicbrainz.org/ws/2/recording/"
    safe_title = title.replace('"', "")
    safe_artist = artist_name.replace('"', "")
    params = {
        "query": (f'recording:"{safe_title}" '
                  f'AND artist:"{safe_artist}" '
                  f'AND status:official AND primarytype:album'),
        "fmt": "json",
        "limit": 10,
    }
    data = _mb_request(url, params=params)
    if not data:
        return []
    return data.get("recordings", [])


def recording_album_year(artist_name, title):
    """Return ``(album, year)`` for a recording, or ``(None, None)``.

    Search hits are only trusted when their artist credit matches the file's
    artist tag, so covers and same-name songs are not mislabelled. Studio
    album release groups (no live/compilation secondary type) are ranked by
    the first release date of the recording they belong to, with search
    relevance as the tie-breaker. The earliest release date found for the
    winner becomes the year.
    """
    try:
        recordings = _mb_search_recordings(artist_name, title)
    except Exception:
        return None, None

    candidates = {}
    for recording in recordings:
        if not any(
            _normalize_for_comparison(c.get("name", ""))
            == _normalize_for_comparison(artist_name)
            for c in recording.get("artist-credit", [])
        ):
            continue
        first = recording.get("first-release-date") or "9999"
        score = recording.get("score", 0)
        for release in recording.get("releases", []):
            group = release.get("release-group", {})
            if group.get("primary-type") != "Album":
                continue
            if group.get("secondary-types"):
                continue
            rgid = group.get("id")
            if not rgid:
                continue
            cand = candidates.setdefault(rgid, {
                "first": first,
                "score": score,
                "title": group.get("title") or release.get("title"),
                "year": None,
            })
            cand["first"] = min(cand["first"], first)
            cand["score"] = max(cand["score"], score)
            date = (release.get("date") or "")[:4]
            if date.isdigit() and (
                    cand["year"] is None or date < cand["year"]):
                cand["year"] = date

    if not candidates:
        return None, None

    best = min(candidates.values(),
               key=lambda c: (c["first"], -c["score"],
                              c["year"] or "9999"))
    return best["title"], best["year"]


def _lastfm_get_top_tags(artist_name):
    api_key = os.getenv("LASTFM_API_KEY")
    if not api_key:
        return None
    time.sleep(0.5)
    url = "http://ws.audioscrobbler.com/2.0/"
    params = {
        "method": "artist.gettoptags",
        "artist": artist_name,
        "api_key": api_key,
        "format": "json",
    }
    try:
        resp = requests.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
        tags = data.get("toptags", {}).get("tag", [])
        if tags:
            return [t["name"] for t in tags]
    except Exception:
        pass
    return None


DZ_HEADERS = {"User-Agent": "MusicClassifier/1.0 (opencode-project)"}


def _deezer_search_artist(name):
    url = "https://api.deezer.com/search/artist"
    params = {"q": name, "limit": 1}
    resp = requests.get(url, params=params, headers=DZ_HEADERS)
    resp.raise_for_status()
    data = resp.json()
    return data["data"][0] if data.get("data") else None


def _deezer_top_tracks(artist_id, limit=5):
    url = f"https://api.deezer.com/artist/{artist_id}/top"
    params = {"limit": limit}
    resp = requests.get(url, params=params, headers=DZ_HEADERS)
    resp.raise_for_status()
    data = resp.json()
    return data.get("data", [])


def recommend_top_tracks(artist_name):
    print(f"  Looking up '{artist_name}' on Deezer...")
    artist = _deezer_search_artist(artist_name)
    if not artist:
        print(f"  No Deezer results for '{artist_name}'")
        return

    matched = artist.get("name", "?")
    print(f"  Deezer matched: '{matched}'")
    time.sleep(0.5)

    tracks = _deezer_top_tracks(artist["id"])
    if not tracks:
        print("  No top tracks found.")
        return

    print("  Top tracks:")
    for i, track in enumerate(tracks, 1):
        title = track.get("title", "?")
        duration = track.get("duration", 0)
        mins, secs = divmod(duration, 60)
        print(f"    {i}. {title}  ({mins}:{secs:02d})")


FILTERED_TAGS = {
    "2008 universal fire victim",
}


GENRE_MAP = {
    "funk_disco": [
        "funk", "disco", "nu disco", "boogie",
        "disco house", "electro funk"
    ],
    "rock": [
        "rock", "garage rock", "hard rock",
        "alternative rock", "indie rock",
        "punk", "hardcore", "post-punk", "emo",
        "pop", "synthpop", "electropop"
    ],
    "metal": [
        "metal", "thrash metal", "doom metal"
    ],
    "electronic": [
        "electro", "edm", "house", "techno",
        "synthwave", "electronica", "ambient"
    ],
    "hiphop": [
        "hip hop", "rap", "trap"
    ],
    "jazz_soul_rnb": [
        "jazz", "soul", "r&b", "neo soul"
    ],
    "classical": [
        "classical", "baroque", "orchestra"
    ],
    "soundtrack": [
        "soundtrack", "score", "film score",
        "video game music", "game soundtrack",
        "movie soundtrack"
    ],
    "comedy_fun": [
        "comedy", "fun", "jokes", "humor",
        "parody", "novelty", "funny",
        "comedy rock", "comedy rap"
    ],
    "swing": [
        "swing", "big band", "traditional jazz",
        "dixieland", "ragtime", "vocal jazz",
        "easy listening", "lounge",
        "30s", "40s", "1930s", "1940s"
    ],
    "rock-n-roll": [
        "rock and roll", "rock n roll", "rock & roll",
        "rockabilly", "rock-a-billy",
        "doo wop", "doo-wop",
        "50s", "1950s", "fifties",
        "oldies", "rhythm and blues",
        "elvis", "buddy holly", "chuck berry",
        "little richard", "jerry lee lewis"
    ]
}

GENRE_FOLDERS = set(GENRE_MAP.keys()) | {"other"}


COMEDY_KEYWORDS = GENRE_MAP["comedy_fun"]


def classify(genres):
    genre_text = " ".join(genres).lower()

    if any(re.search(rf"\b{re.escape(kw)}\b", genre_text) for kw in COMEDY_KEYWORDS):
        return "comedy_fun"

    scores = {}
    for bucket, keywords in GENRE_MAP.items():
        score = sum(keyword in genre_text for keyword in keywords)
        scores[bucket] = score

    max_score = max(scores.values())
    if max_score == 0:
        return "other"

    candidates = [bucket for bucket, score in scores.items() if score == max_score]

    priority = ["soundtrack", "classical", "swing", "rock-n-roll", "rock", "metal", "funk_disco",
                "electronic", "hiphop", "jazz_soul_rnb", "comedy_fun"]
    for p in priority:
        if p in candidates:
            return p

    return candidates[0]


def deduplicate(artists, threshold=90):
    canonical = []
    mapping = {}

    for artist in artists:
        found = False

        for existing in canonical:
            score = fuzz.ratio(
                artist.lower(),
                existing.lower()
            )

            if score >= threshold:
                mapping[artist] = existing
                found = True
                break

        if not found:
            canonical.append(artist)
            mapping[artist] = artist

    return canonical, mapping


LANGUAGE_MAP = {
    "english": "eng", "anglais": "eng", "ingles": "eng",
    "french": "fra", "francais": "fra", "français": "fra",
    "spanish": "spa", "espanol": "spa", "español": "spa", "castellano": "spa",
    "german": "deu", "deutsch": "deu", "allemand": "deu",
    "italian": "ita", "italiano": "ita",
    "portuguese": "por", "portugues": "por", "português": "por",
    "dutch": "nld", "nederlands": "nld", "hollandais": "nld",
    "japanese": "jpn", "nihongo": "jpn", "日本語": "jpn",
    "chinese": "chi", "mandarin": "chi", "cantonese": "chi", "中文": "chi",
    "korean": "kor", "hangul": "kor", "한국어": "kor",
    "russian": "rus", "russkiy": "rus", "русский": "rus",
    "swedish": "swe", "svenska": "swe",
    "danish": "dan", "dansk": "dan",
    "norwegian": "nor", "norsk": "nor",
    "finnish": "fin", "suomi": "fin",
    "polish": "pol", "polski": "pol",
    "czech": "ces", "cestina": "ces", "čeština": "ces",
    "hungarian": "hun", "magyar": "hun",
    "greek": "ell", "ellinika": "ell", "ελληνικά": "ell",
    "turkish": "tur", "turkce": "tur", "türkçe": "tur",
    "arabic": "ara", "العربية": "ara",
    "hindi": "hin", "हिन्दी": "hin",
    "latin": "lat",
    "instrumental": "zxx",
}


def get_artist_genres_and_language(artist_name, file_path=None):
    artist = None
    try:
        artist = _mb_search_artist(artist_name)
    except Exception as e:
        print(f"    MusicBrainz search error for '{artist_name}': {e}")

    if not artist:
        print(f"    MusicBrainz: no artist match for '{artist_name}'")
        lf_tags = _lastfm_get_top_tags(artist_name)
        if lf_tags:
            print(f"    Last.fm fallback tags: {lf_tags}")
            return lf_tags, None, artist_name
        print(f"    Last.fm: no tags for '{artist_name}'")
        # Fall back to existing file tags
        if file_path:
            existing_genres, _ = _read_existing_tags(file_path)
            if existing_genres:
                genres = sorted(existing_genres)
                print(f"    Using existing file tags: {genres}")
                return genres, None, artist_name
        return [], None, None

    mbid = artist["id"]
    matched = artist.get("name", "?")

    print(f"    MusicBrainz matched: '{matched}' (MBID: {mbid})")

    if _normalize_for_comparison(matched) != _normalize_for_comparison(artist_name):
        print(f"    Name mismatch: '{matched}' != '{artist_name}', trying Last.fm")
        lf_tags = _lastfm_get_top_tags(artist_name)
        if lf_tags:
            print(f"    Last.fm tags: {lf_tags}")
            return lf_tags, None, artist_name
        print(f"    Last.fm: no tags for '{artist_name}'")
        # Fall back to existing file tags
        if file_path:
            existing_genres, _ = _read_existing_tags(file_path)
            if existing_genres:
                genres = sorted(existing_genres)
                print(f"    Using existing file tags: {genres}")
                return genres, None, artist_name
        return [], None, matched

    tags = None
    try:
        tags = _mb_artist_tags(mbid)
    except Exception as e:
        print(f"    MusicBrainz tag fetch error: {e}")

    if not tags:
        print(f"    MusicBrainz: no tags for '{matched}'")
        lf_tags = _lastfm_get_top_tags(artist_name)
        if lf_tags:
            print(f"    Last.fm tags: {lf_tags}")
            return lf_tags, None, matched or artist_name
        print(f"    Last.fm: no tags for '{artist_name}'")
        # Fall back to existing file tags
        if file_path:
            existing_genres, _ = _read_existing_tags(file_path)
            if existing_genres:
                genres = sorted(existing_genres)
                print(f"    Using existing file tags: {genres}")
                return genres, None, matched or artist_name
        return [], None, matched

    sorted_tags = sorted(tags, key=lambda t: t.get("count", 0), reverse=True)
    genres = [t["name"] for t in sorted_tags
              if t["name"].strip().lower() not in FILTERED_TAGS]

    print(f"    MusicBrainz tags: {genres}")

    language = None
    for tag in sorted_tags:
        name = tag["name"].strip().lower()
        if name in LANGUAGE_MAP:
            language = LANGUAGE_MAP[name]
            print(f"    Language: {language} (from tag '{tag['name']}')")
            break

    return genres, language, matched


def _read_existing_tags(file_path):
    file_path = Path(file_path)
    ext = file_path.suffix.lower()
    existing_genres = set()
    existing_language = None

    if ext == ".mp3":
        try:
            audio = EasyID3(file_path)
            genre_str = audio.get("genre", [""])[0]
            existing_genres = {g.strip().lower() for g in genre_str.split(",") if g.strip()}
        except (ID3NoHeaderError, MutagenError):
            pass
        try:
            from mutagen.id3 import ID3
            id3 = ID3(file_path)
            tlan = id3.get("TLAN")
            if tlan:
                existing_language = str(tlan.text[0]).strip().lower()
        except Exception:
            pass
    elif ext == ".flac":
        try:
            from mutagen.flac import FLAC
            audio = FLAC(file_path)
            existing_genres = {g.strip().lower() for g in audio.get("GENRE", [])}
            lang_list = audio.get("LANGUAGE", [])
            if lang_list:
                existing_language = lang_list[0].strip().lower()
        except Exception:
            pass

    return existing_genres, existing_language


def _file_already_tagged(file_path, genres, language):
    existing_genres, existing_language = _read_existing_tags(file_path)
    target_genres = {g.strip().lower() for g in genres[:3]}
    if target_genres and target_genres != existing_genres:
        return False
    if language and existing_language and existing_language != language.lower():
        return False
    return True


def tag_audio_file(file_path, genres, language=None):
    file_path = Path(file_path)
    genres = genres[:3]
    if not genres:
        return

    if _file_already_tagged(file_path, genres, language):
        return

    ext = file_path.suffix.lower()

    if ext == ".mp3":
        try:
            audio = EasyID3(file_path)
        except ID3NoHeaderError:
            audio = EasyID3()
        audio["genre"] = ", ".join(genres)
        audio.save(file_path)
        if language:
            from mutagen.id3 import ID3, TLAN
            try:
                id3 = ID3(file_path)
            except ID3NoHeaderError:
                id3 = ID3()
            id3["TLAN"] = TLAN(encoding=3, text=language)
            id3.save(file_path)
    elif ext == ".flac":
        from mutagen.flac import FLAC

        audio = FLAC(file_path)
        audio["GENRE"] = genres
        if language:
            audio["LANGUAGE"] = [language]
        audio.save()
    else:
        print(f"  Unsupported format: {file_path} ({ext})")


def _text_tag_from_audio(file_path, mp3_key, flac_key):
    """Read a single text tag from an MP3 (EasyID3) or FLAC file."""
    try:
        audio = EasyID3(file_path)
        return audio.get(mp3_key, [None])[0]
    except (ID3NoHeaderError, MutagenError):
        pass
    try:
        from mutagen.flac import FLAC
        values = FLAC(file_path).get(flac_key, [])
        return values[0] if values else None
    except Exception:
        return None


def artist_from_audio(file_path):
    return _text_tag_from_audio(file_path, "artist", "ARTIST")


def title_from_audio(file_path):
    return _text_tag_from_audio(file_path, "title", "TITLE")


def _existing_album_year(file_path):
    """Return the ``(album, year)`` already stored in the file's tags."""
    file_path = Path(file_path)
    ext = file_path.suffix.lower()
    album = date = None

    if ext == ".mp3":
        try:
            audio = EasyID3(file_path)
            album = audio.get("album", [None])[0]
            date = audio.get("date", [None])[0]
        except (ID3NoHeaderError, MutagenError):
            return None, None
    elif ext == ".flac":
        try:
            from mutagen.flac import FLAC
            audio = FLAC(file_path)
            album = (audio.get("ALBUM") or [None])[0]
            date = (audio.get("DATE") or [None])[0]
        except Exception:
            return None, None
    else:
        return None, None

    year = str(date)[:4] if date else None
    return album, year


def tag_audio_metadata(file_path, album=None, year=None):
    """Write missing album/year tags. Returns True if anything was written."""
    file_path = Path(file_path)
    existing_album, existing_year = _existing_album_year(file_path)
    album = None if existing_album else album
    year = None if existing_year else year
    if not album and not year:
        return False

    ext = file_path.suffix.lower()
    if ext == ".mp3":
        try:
            audio = EasyID3(file_path)
        except ID3NoHeaderError:
            audio = EasyID3()
        if album:
            audio["album"] = album
        if year:
            audio["date"] = year
        audio.save(file_path)
    elif ext == ".flac":
        from mutagen.flac import FLAC
        audio = FLAC(file_path)
        if album:
            audio["ALBUM"] = album
        if year:
            audio["DATE"] = year
        audio.save()
    else:
        return False
    return True


def tag_library_genres(library_path, dry_run=False):
    library = resolve_library_path(library_path)

    files = audio_files(library)
    if not files:
        print("No audio files found.")
        return

    print(f"Found {len(files)} audio files")
    cache = {}

    for f in files:
        rel = f.relative_to(library)
        artist_name = artist_from_audio(f)
        if not artist_name:
            print(f"  No artist tag: {rel}")
            continue

        if artist_name not in cache:
            print(f"\n  Looking up: {artist_name}")
            genres, language, matched = get_artist_genres_and_language(artist_name, file_path=f)
            cache[artist_name] = (genres, language, matched)

        genres, language, matched = cache[artist_name]

        if matched and _normalize_for_comparison(matched) != _normalize_for_comparison(artist_name):
            print(f"  Skipping: MB matched '{matched}' != file artist '{artist_name}'")
            continue

        if not genres:
            continue

        top_genres = genres[:3]

        if dry_run:
            print(f"  Would tag: {rel}")
            print(f"    Artist: {artist_name}")
            print(f"    Genres: {', '.join(top_genres)}")
            print(f"    Language: {language or 'unknown'}")
            continue

        if _file_already_tagged(f, top_genres, language):
            continue

        try:
            tag_audio_file(f, top_genres, language)
            print(f"  Tagged: {rel}")
            print(f"    Artist: {artist_name}")
            print(f"    Genres: {', '.join(top_genres)}")
            print(f"    Language: {language or 'unknown'}")
        except Exception as e:
            print(f"  Error tagging {rel}: {e}")


def tag_library_metadata(library_path, dry_run=False):
    """Fill missing album/year tags from MusicBrainz recordings."""
    library = resolve_library_path(library_path)

    files = audio_files(library)
    if not files:
        print("No audio files found.")
        return

    print(f"Found {len(files)} audio files")
    cache = {}

    for f in files:
        rel = f.relative_to(library)

        existing_album, existing_year = _existing_album_year(f)
        if existing_album and existing_year:
            continue

        artist_name = artist_from_audio(f)
        title = title_from_audio(f)
        if not artist_name or not title:
            print(f"  Skipping {rel}: no artist/title tag")
            continue

        key = (artist_name, title)
        if key not in cache:
            print(f"\n  Looking up: {artist_name} - {title}")
            cache[key] = recording_album_year(artist_name, title)

        album, year = cache[key]
        if not album and not year:
            print(f"  No MusicBrainz match: {rel}")
            continue

        if dry_run:
            print(f"  Would tag: {rel}")
            print(f"    Album: {album or 'unknown'}")
            print(f"    Year: {year or 'unknown'}")
            continue

        try:
            if tag_audio_metadata(f, album, year):
                print(f"  Tagged: {rel}")
                print(f"    Album: {album or 'unknown'}")
                print(f"    Year: {year or 'unknown'}")
        except Exception as e:
            print(f"  Error tagging {rel}: {e}")


def reorganize_by_bpm(folder, dry_run=False):
    mp3_files = glob.glob(os.path.join(folder, "*.mp3"))
    if not mp3_files:
        print(f"No MP3 files found in {folder}")
        return

    skipped_no_bpm = []
    moved = 0
    skipped_same = 0

    for mp3_path in sorted(mp3_files):
        basename = os.path.basename(mp3_path)
        bpm = extract_bpm(basename)

        if bpm is None:
            skipped_no_bpm.append(basename)
            continue

        target_dir = os.path.join(folder, bpm_folder(bpm))
        target_path = os.path.join(target_dir, basename)

        if os.path.abspath(mp3_path) == os.path.abspath(target_path):
            skipped_same += 1
            continue

        if dry_run:
            print(f"  move: {basename} -> {bpm_folder(bpm)}/")
        else:
            os.makedirs(target_dir, exist_ok=True)
            shutil.move(mp3_path, target_path)

        moved += 1

    print(f"\nMoved: {moved}")
    print(f"Already in place: {skipped_same}")
    print(f"No BPM tag: {len(skipped_no_bpm)}")
    if skipped_no_bpm:
        for name in skipped_no_bpm:
            print(f"  {name}")
