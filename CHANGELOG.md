# Changelog

## [2.0.4] - 2026-12-05
### Added
- **BPM tapper UI improvements**: pause/resume toggle, stop button, disabled play while playing, song duration display, nicer buttons.
- **Existing file tag fallback for genre classification**: When MusicBrainz and Last.fm both return no genres for an artist, `classify-organize` now falls back to the file's existing genre tags (e.g. `indie rock`, `alternative rock`) to classify and move the file to the correct genre folder instead of leaving it in `other/`.
- **Verbose classification logging**: `get_artist_genres_and_language` now logs each lookup step (MusicBrainz match, MB tags, Last.fm fallback, file tag fallback) so the full classification process is visible when running `classify-organize` or `tag-library-genres`.
- **MusicBrainz 5xx retry**: Transient MusicBrainz server errors (e.g. 503 Service Unavailable) are now retried up to 3 times with exponential backoff before falling through to Last.fm and existing file tags.

## [2.0.3] - 2026-11-27
### Added
- **Auto-load `.env` files** via `python-dotenv` — Last.fm API key can now be set in a `.env` file in the project root (e.g. `LASTFM_API_KEY=your_key`) and is automatically loaded. No need to export in shell.
- Added `python-dotenv` to dependencies.

### Changed
- **Improved classification documentation**: README now explains the 10-candidate fuzzy artist search and genre priority tie-breaking (soundtrack > classical > swing > rock-n-roll > rock > metal > funk_disco > electronic > hiphop > jazz_soul_rnb > comedy_fun).
- **Last.fm fallback** now works out-of-the-box with `.env` file — tested with "Paul Howard's Quality Serenaders" correctly classified as swing via Last.fm.

## [2.0.2] - 2026-11-27
### Changed
- **Inverted flags for `classify-organize`**: By default, all steps run (tag genres, tag metadata, organize/move). Added `--skip-genres`, `--skip-metadata`, `--skip-move` to disable specific steps. Replaces previous `--tag-genres`/`--tag-metadata` opt-in flags.
- **Default behavior**: `classify-organize /path` now tags genres + metadata + moves files. Use `--tag-only` for tag-only mode (unchanged).

## [2.0.1] - 2026-11-27
### Fixed
- **Artist search improved**: `_mb_search_artist` now fetches up to 10 candidates and picks the best fuzzy match instead of taking the first result. Fixes "Don Davis" being misidentified as "Miles Davis"
- **Genre classification tie-breaking**: Added priority order so "soundtrack" wins over "electronic" when both score equally (e.g. Don Davis). Priority: soundtrack > classical > swing > rock-n-roll > rock > metal > funk_disco > electronic > hiphop > jazz_soul_rnb > comedy_fun
- **Unsupported format bug**: Fixed `UnboundLocalError` in `_existing_album_year` for non-MP3/FLAC files

### Added
- **New flags for `classify-organize`**: `--tag-genres` (tag MusicBrainz genres/language), `--tag-metadata` (fill album/year from MusicBrainz), and `-n/--dry-run` (preview without writing). Can combine with existing `--tag-only`. Merges functionality from `tag-library-genres` and `tag-library-metadata` into the main command.

## [2.0.0] - 2026-11-15
### Added
- `tag-library-metadata` command: fills missing album and year tags from
  MusicBrainz, ranking official studio-album release groups, verifying the
  artist credit before writing and leaving existing tags untouched (`-n`
  for dry-run). Matching is best effort. Tests added
### Changed
- Package build and environment management moved from Poetry to uv:
  `pyproject.toml` now uses PEP 621 `[project]` metadata and the
  `uv_build` backend, `poetry.lock` was replaced by `uv.lock`, and the
  dev dependencies live in a PEP 735 `[dependency-groups]` table
- **Python 3.14 or newer is now required** (`requires-python = ">=3.14"`)
- Dropped the standalone `pygame` dependency: `pygame-ce` is the only
  one with Python 3.14+ wheels and provides the same `pygame` module
- README and AGENTS build/publish instructions now use
  `uv sync`, `uv run`, `uv build` and `uvx twine`
- Library commands are now tag-driven instead of folder-driven, for
  libraries without artist folders (e.g. flat genre folders):
  - `classify-organize` reads the `artist` tag of every MP3/FLAC,
    deduplicates names, updates the tag, and moves files directly into
    their genre folder (`rock/`, `jazz_soul_rnb/`, ...). No artist
    subfolders are created; files already in the right genre folder and
    files inside a `swing/<bpm>/` folder are left where they are
  - `scan-library` counts songs per artist tag across the whole library
    instead of walking artist folders, and no longer prompts to delete
    empty artist folders
  - `discover-from-library` `remove` now deletes every file tagged with
    that artist and prunes folders left empty (previously removed the
    whole `genre/Artist` folder)
- `audio_files()` in `utils.py` now recurses, and the duplicated
  recursive MP3/FLAC scan was replaced with it
- Removed `_artist_folder_key`, `update_artist_tag_inner` and
  `merge_into`, no longer needed without folder renaming/merging
- Removed unused imports and locals across the package and tests, plus
  two f-strings with no placeholders
- Tests rewritten around tag-driven behaviour (176 total)

## [1.0.4] - 2026-10-18
### Fixed
- `classify-organize` crashed with `FileNotFoundError [WinError 2]` on
  Windows when an artist tag's capitalization differed from the artist
  folder name (e.g. tag `King Gizzard & The Lizard Wizard` vs folder
  `King Gizzard & the Lizard Wizard`). On case-insensitive filesystems
  the loose-file pass registered the same directory twice, so the second
  entry tried to rename a folder that had already been moved into a
  genre folder. Artist folders are now matched case-insensitively and
  reused instead of duplicated
- `classify-organize` no longer treats a case-only rename as a merge:
  `target.exists()` is true for a case variant of the source folder on
  Windows, which made it merge a folder into itself and delete its
  contents. A `samefile` check now routes this to a plain rename
- `classify-organize` skips (with a warning) artist folders that no
  longer exist instead of crashing mid-run
- 8 new tests in `tests/test_cli.py` (166 total)
- `classify-organize` silently skipped FLAC files when rewriting the
  `artist` tag after a folder rename — `update_artist_tag_inner` only
  used EasyID3, which cannot read FLAC. It now delegates to
  `_set_artist_tag`, which handles MP3 and FLAC
- `archive-download` and `music-tapper` never skipped already-processed
  files across runs: both called `load_processed_set()` without the CSV
  path, so the set was always empty despite `processed.csv` being
  written. The output CSV path is now passed (the filename/path checks
  in `pipeline.py` still compare against the `id` column and remain
  inert; only archive identifiers are matched)
### Changed
- Removed the duplicated MP3 tag-writing block by merging
  `update_artist_tag_inner` into `_set_artist_tag`
- Removed the unused `MP3` import from `utils.py` and a single-element
  loop in `archive.py`
- 3 new tests in `tests/test_cli.py` (166 → 169 total)

## [1.0.3] - 2026-10-14
### Fixed
- CLI commands (`music-tapper`, `classify-organize`, `scan-library`,
  `discover-from-library`, `tag-library-genres`) now accept native Windows
  paths (e.g. `C:\Music`). `resolve_library_path` tries the path as given
  before falling back to the WSL `/mnt/<drive>` form, so the same argument
  works on Windows, WSL, and Linux/macOS

## [1.0.2] - 2026-07-27
### Added
- `--tag-only` flag on `classify-organize` — tags genres and normalizes artist names in-place without moving folders into genre directories
### Fixed
- YouTube downloads with missing artist rename files from `NA - title.mp3` to `title.mp3`


## [1.0.1] - 2026-07-12
### Fixed
- Link to changelog
- Version in changelog

## [1.0.0] - 2026-07-12

### Added
- `extract_bpm()` in `audio.py` — extracts BPM from `(BPM)` prefix in filenames
- `reorganize_by_bpm()` in `utils.py` — reorganize MP3s into BPM range folders
- 10 new tests for `extract_bpm()` and `reorganize_by_bpm()` (135 total)
- `.gitignore` — properly ignores `__pycache__/`, `.coverage`, `*:Zone.Identifier`
- `ui.png` screenshot in README BPM tapping controls section
- `ffmpeg`/`ffprobe` check in `youtube.py` — clear error with install instructions if missing
- `deno` added to requirements — YouTube downloads now require a JS runtime

### Changed
- Flattened `tapper/` sub-package into `music_classifier/` (removed sub-package)
- Renamed `audio_utils.py` → `audio.py`
- `shutil.move` replaces `os.rename` in `audio.py` for cross-device moves
- `music-tapper` now defaults `--out` to the input folder
- README: updated commands table, project structure, test counts, and BPM UI screenshot

### Fixed
- Removed broken `is_duplicate()` from `csv_store.py` (undefined `SequenceMatcher`)
- Fixed empty `downloaded` list in `youtube.py`
- Fixed missing `continue` after processed check in `pipeline.py`

### Removed
- `scripts/reorganize_by_bpm.py` — functionality moved to `utils.reorganize_by_bpm()`
- `STOPWORDS`, `get_artist_genres()`, `get_artist_language()`, `get_metadata()`, `classify_artists()`, `artist_from_mp3()` from `utils.py`
- All `[DEBUG]` prints from `utils.py` and `cli.py`
- `tap-bpm` entry point (replaced by standalone `music-tapper` command)
