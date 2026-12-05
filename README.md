# Music Classifier & Cleaner

Classifies a music library by artist genre (via MusicBrainz), reorganises folders by genre, and taps BPMs for local MP3 collections.

See [CHANGELOG.md](https://github.com/MarcRamos/music-classifier-cleaner/blob/main/CHANGELOG.md) for version history.

## Commands

| Command | Purpose |
|---|---|
| `classify-organize` | Scan library, classify artists by genre via MusicBrainz, tag genres/metadata, reorganise into genre folders |
| `classify-organize --tag-only` | Tag genres and normalize artist names in-place without moving folders |
| `classify-organize --skip-genres` | Skip tagging files with MusicBrainz genres and language |
| `classify-organize --skip-metadata` | Skip filling missing album/year tags from MusicBrainz |
| `classify-organize --skip-move` | Skip moving files into genre folders (still tags genres/metadata) |
| `scan-library` | Scan library for artists with few songs, output a CSV for manual review |
| `discover-from-library` | Process the review CSV — remove artist folders or explore top tracks via Deezer |
| `tag-library-genres` | Tag all audio files with top 3 MusicBrainz genres + language tag |
| `tag-library-metadata` | Fill missing album and year tags from MusicBrainz |
| `archive-download` | Download from archive.org, tap BPM interactively, and organize by BPM range |
| `music-tapper` | Tap BPM for local MP3s in a folder and organize by BPM range |
| `download-ytmusic` | Download audio from YouTube Music playlists as MP3 |

All commands are available after `uv sync` — run them through `uv run <command>`. To install them system-wide, use `uv tool install .`.

### Paths

Path arguments can be given in the native form for your platform and are resolved automatically:

- Windows: `C:\Music` or `C:/Music`
- WSL: `/mnt/c/Music`
- Linux / macOS: `/home/user/Music`

The same argument works everywhere, so `music-tapper "C:\Music"` on Windows and `music-tapper /mnt/c/Music` inside WSL both resolve to the same folder.

## Configuration

| Variable | Required | Description |
|---|---|---|
| `LASTFM_API_KEY` | No | Last.fm API key — enables Last.fm fallback when MusicBrainz has no data for an artist. Get one at https://www.last.fm/api/account/create |

Set it in your shell profile, pass it inline, or create a `.env` file in the project root:

```bash
# Shell profile (permanent)
export LASTFM_API_KEY=your_key_here

# Inline (single run)
LASTFM_API_KEY=your_key_here classify-organize /path

# .env file (auto-loaded via python-dotenv)
echo "LASTFM_API_KEY=your_key_here" > .env
```

The tool automatically loads `.env` files using `python-dotenv`, so you don't need to export the variable manually.

---

### `classify-organize` — Classify and organise by genre

Reads the artist from each audio file's `artist` tag (folder names are ignored) and groups files by artist. For each artist:

1. **Deduplicates** similar names using fuzzy matching (e.g. `"Greenday"` → `"Green Day"`)
2. **Updates** the `artist` tag to the canonical name
3. **Queries MusicBrainz** for the artist's genre tags — now searches up to 10 candidates and picks the best fuzzy match (fixes cases like "Don Davis" being misidentified as "Miles Davis")
4. **Classifies** the tags into one of the predefined genre buckets via keyword matching — with priority tie-breaking: soundtrack > classical > swing > rock-n-roll > rock > metal > funk_disco > electronic > hiphop > jazz_soul_rnb > comedy_fun
5. **Moves** the files into the matching genre folder directly (or `other/` if nothing matched) — no artist subfolders are created

**Existing tag fallback:** If MusicBrainz and Last.fm both return no genres for an artist, the tool falls back to the file's existing genre tags (e.g. `indie rock`, `alternative rock`) to classify and move the file to the correct genre folder instead of leaving it stuck in `other/`.

Files already in the right genre folder are left alone, and files sitting in old artist subfolders are moved up into the genre folder. `swing` files go into `swing/` (they are categorised later by BPM), and files already inside a `swing/<bpm>/` folder are not moved.

**Last.fm fallback:** If MusicBrainz has no data for an artist (or tags are empty), the tool falls back to Last.fm tags. Set the `LASTFM_API_KEY` environment variable to enable this (see [Configuration](#configuration)). The tool auto-loads `.env` files via `python-dotenv`.

**Default (all steps):** Tag genres, tag metadata, move files.

```bash
classify-organize /path/to/music/library
```

**`--tag-only`:** Tag genres and normalize artist names in-place without moving files.

```bash
classify-organize /path/to/music/library --tag-only
```

**`--skip-genres`:** Skip tagging files with MusicBrainz genres and language.

```bash
classify-organize /path/to/music/library --skip-genres
```

**`--skip-metadata`:** Skip filling missing album and year tags from MusicBrainz.

```bash
classify-organize /path/to/music/library --skip-metadata
```

**`--skip-move`:** Skip moving files into genre folders (still tags genres/metadata).

```bash
classify-organize /path/to/music/library --skip-move
```

**Combined skip:** Only move files (skip tagging).

```bash
classify-organize /path/to/music/library --skip-genres --skip-metadata
```

**Dry-run** (preview without writing tags or moving files):

```bash
classify-organize /path/to/music/library -n
```

---

### `scan-library` — Scan for sparse artists

Walks every audio file in the library, reads its `artist` tag, and writes a CSV of artists with few songs for manual review.

- Counts per artist tag, regardless of folder layout
- `genre` is the top-level genre folder the file lives in, or `"root"` for files outside one
- Outputs `artists_to_review.csv` in the library root with columns: `artist`, `genre`, `song_count`, `path`, `decision`

```bash
# Default threshold: 4 songs
scan-library /path/to/music/library

# Custom threshold
scan-library /path/to/music/library -t 3
```

After filling in the `decision` column (`remove` or `explore`), process the CSV with `discover-from-library`.

---

### `discover-from-library` — Process review decisions

Reads the CSV produced by `scan-library` and acts on each row:

- **`remove`** — deletes every audio file tagged with that artist and prunes folders left empty
- **`explore`** — looks up the artist on Deezer and prints their top 5 tracks with durations

```bash
discover-from-library /path/to/artists_to_review.csv
```

---

### `tag-library-genres` — Tag library with genres from MusicBrainz

Recursively walks every `.mp3` and `.flac` file in the library. For each file:

1. **Reads the artist** from the file's metadata (EasyID3 for MP3, FLAC Vorbis comments for FLAC)
2. **Looks up the artist** on MusicBrainz — fetches genre tags and detects language from tags
3. **Verifies the match** — only tags the file if the MusicBrainz matched name matches the file's artist tag (case-insensitive). Skips if they differ (e.g. MusicBrainz returned a different artist)
4. **Writes tags** — up to 3 genre tags and an ISO 639-2 language code
5. **Skips already-tagged** files — checks existing tags before querying or writing

Caches MusicBrainz results per artist so files by the same artist only trigger one API lookup.

**Last.fm fallback:** If MusicBrainz has no genre data for an artist, the tool falls back to Last.fm tags. Set the `LASTFM_API_KEY` environment variable to enable this (see [Configuration](#configuration)). Language detection is not available from Last.fm.

```bash
# Preview only (no files are modified)
tag-library-genres /path/to/music/library -n

# Tag all files
tag-library-genres /path/to/music/library
```

**Tags written:**

| Format | Genre | Language |
|---|---|---|
| MP3 | `TCON` frame — comma-separated string (e.g. `"Swing, Jazz, Big Band"`) | `TLAN` frame — ISO 639-2 code (e.g. `"eng"`) |
| FLAC | Multiple `GENRE` Vorbis comments | `LANGUAGE` Vorbis comment |

---

### `tag-library-metadata` — Tag album and year from MusicBrainz

Recursively walks every `.mp3` and `.flac` file and fills the album and year tags that are missing. For each file:

1. **Reads the artist and title** from the file's tags
2. **Searches MusicBrainz** for official studio-album recordings of that track (`recording:"title" AND artist:"artist" AND status:official AND primarytype:album`)
3. **Verifies the match** — skips recordings whose artist credit does not match the file's artist tag, and ignores live/compilation albums
4. **Ranks the albums** — the album behind the earliest matching recording wins, with search relevance as the tie-breaker
5. **Writes** the album (release-group title) and year (earliest release date found), leaving existing values untouched

Files that already have both album and year are skipped without an API call. Results are cached per `artist - title`, and MusicBrainz requests are rate-limited to one per second. Matching is best effort: covers, compilations and songs with many reissues may be skipped, and the year can be a remaster or reissue date rather than the original release.

```bash
# Preview only (no files are modified)
tag-library-metadata /path/to/music/library -n

# Tag missing album/year
tag-library-metadata /path/to/music/library
```

**Tags written:**

| Format | Album | Year |
|---|---|---|
| MP3 | `TALB` frame | `TDRC` frame (e.g. `"1997"`) |
| FLAC | `ALBUM` Vorbis comment | `DATE` Vorbis comment |

---

### `archive-download` — Download from archive.org

Downloads songs from archive.org, measures BPM interactively, and organizes files into BPM-range folders. Files that already have a BPM tag or `[BPM]` in the filename are skipped.

A `processed.csv` is written in the output directory, tracking every downloaded and processed file (artist, title, BPM, filename, archive ID). On subsequent runs, files already present in the CSV are skipped, avoiding duplicate downloads.

```bash
archive-download \
    --text "swing jazz" \
    --artist "count basie" \
    --year-from 1930 \
    --year-to 1945 \
    --out library/
```

---

### `music-tapper` — Tap BPM for local MP3s

Scans a single folder for MP3 files and opens an interactive BPM tapping UI. Files that already have a BPM tag or `[BPM]` in the filename are skipped. Organizes processed files into BPM-range folders (tens: `60s/`, `70s/`, ..., `250s/`).

```bash
music-tapper /path/to/mp3s
music-tapper /path/to/mp3s --out /path/to/output
```

**BPM Tapping Controls:**

| Key / Button | Action |
|---|---|
| `SPACE` | Tap BPM |
| `ENTER` | Save BPM |
| `ESC` | Exit |
| `[Play]` | Play |
| `[Pause]` | Stop |
| `[Restart]` | Restart track |
| `[next]` | Skip track |

![BPM Tapping UI](ui.png)

Files are renamed to `(BPM) Artist - Title.mp3` and moved into BPM-range folders under the output directory.

---

### `download-ytmusic` — Download from YouTube Music playlists

Downloads audio from YouTube Music playlist URLs and converts to MP3 (320k) via ffmpeg.

```bash
download-ytmusic "https://music.youtube.com/playlist?list=PL..."
download-ytmusic "https://music.youtube.com/playlist?list=PL..." --out /path/to/dir
```

---

## Developing

**Requirements:** Python 3.14+, [uv](https://docs.astral.sh/uv/getting-started/installation/), [ffmpeg](https://ffmpeg.org/) (`sudo apt install ffmpeg`), [unzip](https://infozip.sourceforge.net/) (`sudo apt install unzip`), [deno](https://deno.land/) (`curl -fsSL https://deno.land/install.sh | sh` — restart your shell after install), and system libraries for `pygame-ce` (`libsdl2-dev`).

```bash
# Clone and install (creates .venv and installs dev dependencies)
git clone https://github.com/MarcRamos/music-classifier-cleaner.git
cd music-classifier-cleaner
uv sync

# Run a command
uv run classify-organize /path/to/music
uv run music-tapper /path/to/mp3s

# Run tests
uv run pytest tests/ -v

# Run with coverage
uv run pytest tests/ --cov=music_classifier --cov-report=term-missing -v
```

When editing, all changes to files under `music_classifier/` take effect immediately (`uv sync` installs the project in editable mode).

---

## Running tests

```bash
# Run all tests (200 tests)
pytest tests/ -v

# Run with coverage
pytest tests/ --cov=music_classifier --cov-report=term-missing -v

# Generate HTML coverage report
pytest tests/ --cov=music_classifier --cov-report=html
open htmlcov/index.html
```

## Project structure

```
music-classifier-cleaner/
├── pyproject.toml              # PEP 621 metadata, uv build config, entry points
├── uv.lock                     # uv lockfile
├── README.md
├── CHANGELOG.md
├── music_classifier/           # Installable Python package
│   ├── __init__.py
│   ├── utils.py                # Genre classification, MusicBrainz, tagging, BPM reorganization
│   ├── cli.py                  # CLI entry point functions (argparse)
│   ├── audio.py                # BPM read/write, sanitize, normalize filenames
│   ├── pipeline.py             # Click CLI: archive-download + music-tapper
│   ├── archive.py              # Archive.org search & download
│   ├── bpm_ui.py               # Pygame BPM tapping UI
│   ├── bpm_organizer.py        # BPM range folder mapping (tens: 60s, 70s, ...)
│   ├── csv_store.py            # CSV tracking of processed files
│   └── youtube.py              # YouTube Music playlist downloader
└── tests/
    ├── __init__.py
    ├── test_cli.py              # 18 tests for cli.py (tag-driven classify/scan)
    ├── test_utils.py           # 144 tests for utils.py (incl. metadata tagging)
    ├── test_tapper.py          # 34 tests for audio, bpm_organizer, csv_store, bpm_ui
    └── test_youtube.py         # 4 tests for youtube.py (200 total)
```
