import argparse
import csv
import shutil
from pathlib import Path

from mutagen import MutagenError
from mutagen.easyid3 import EasyID3

from music_classifier.utils import (
    GENRE_FOLDERS,
    artist_from_audio,
    audio_files,
    classify,
    deduplicate,
    get_artist_genres_and_language,
    normalize_artist,
    recommend_top_tracks,
    resolve_library_path,
    tag_library_genres,
    tag_library_metadata,
    _read_existing_tags,
)


def _set_artist_tag(file_path, artist_name):
    file_path = Path(file_path)
    ext = file_path.suffix.lower()
    if ext == ".mp3":
        try:
            audio = EasyID3(file_path)
            audio["artist"] = artist_name
            audio.save(file_path)
        except MutagenError:
            # ID3NoHeaderError (no tags yet) or unreadable tags
            return
    elif ext == ".flac":
        try:
            from mutagen.flac import FLAC
            audio = FLAC(file_path)
            audio["ARTIST"] = [artist_name]
            audio.save()
        except Exception:
            pass


def _tag_only_main(library):
    files = audio_files(library)
    if not files:
        print("No audio files found.")
        return

    print(f"Found {len(files)} audio files")
    print()

    artist_files = {}
    for f in files:
        artist = artist_from_audio(f)
        if not artist:
            continue
        clean = normalize_artist(artist)
        if not clean:
            continue
        if clean not in artist_files:
            artist_files[clean] = []
        artist_files[clean].append(f)

    if not artist_files:
        print("No artists found.")
        return

    raw_names = list(artist_files.keys())
    _, mapping = deduplicate(raw_names)

    updated = 0
    for raw_name, canonical_name in mapping.items():
        if raw_name == canonical_name:
            continue
        for f in artist_files[raw_name]:
            rel = f.relative_to(library)
            _set_artist_tag(f, canonical_name)
            print(f"  Updated artist: {rel} ({raw_name} -> {canonical_name})")
            updated += 1

    if updated:
        print()
        print(f"Normalized {updated} file(s).")

    print()
    tag_library_genres(library)


def _artist_groups(files):
    """Group audio files by normalized artist tag.

    Returns a dict mapping the normalized artist name to the display name
    from the tag plus the list of files that carry it.
    """
    groups = {}
    for f in files:
        artist = artist_from_audio(f)
        if not artist:
            print(f"Skipping {f.name}: no artist tag")
            continue
        clean = normalize_artist(artist)
        if not clean:
            print(f"Skipping {f.name}: artist '{artist}' normalizes to empty")
            continue
        group = groups.setdefault(clean, {"name": artist, "files": []})
        group["files"].append(f)
    return groups


def _genre_of(file_path, library):
    """Return the genre folder a file lives in, or 'root'."""
    top = file_path.relative_to(library).parts[0]
    return top if top in GENRE_FOLDERS else "root"


def classify_organize_main():
    """Classify artists by genre via MusicBrainz and move files into
    genre folders. Artists are read from each file's ``artist`` tag, not
    from folder names.
    """
    parser = argparse.ArgumentParser(
        description="Classify and organise a music library.")
    parser.add_argument("library", help="Path to the music library root")
    parser.add_argument("--tag-only", action="store_true",
                        help="Tag genres and normalize artist names "
                             "in-place without moving files")
    parser.add_argument("--skip-genres", action="store_true",
                        help="Skip tagging files with MusicBrainz genres and language")
    parser.add_argument("--skip-metadata", action="store_true",
                        help="Skip filling missing album/year tags from MusicBrainz")
    parser.add_argument("--skip-move", action="store_true",
                        help="Skip moving files into genre folders (still tags genres/metadata)")
    parser.add_argument("-n", "--dry-run", action="store_true",
                        help="Preview changes without writing tags or moving files")
    args = parser.parse_args()

    library = resolve_library_path(args.library)

    if args.tag_only:
        _tag_only_main(library)
        return

    # Step 1: Tag genres (unless skipped)
    if not args.skip_genres:
        print(f"Library: {library}")
        print(f"Mode: {'dry-run (no changes)' if args.dry_run else 'live tagging'}")
        print()
        tag_library_genres(library, dry_run=args.dry_run)

    # Step 2: Tag metadata (unless skipped)
    if not args.skip_metadata:
        print(f"Library: {library}")
        print(f"Mode: {'dry-run (no changes)' if args.dry_run else 'live tagging'}")
        print()
        tag_library_metadata(library, dry_run=args.dry_run)

    # Step 3: Organize/move files (unless skipped)
    if not args.skip_move:
        groups = _artist_groups(audio_files(library))
        if not groups:
            print("No artists found")
            return

        _, mapping = deduplicate(list(groups))

        # Fold fuzzy duplicates (e.g. "Greenday" -> "Green Day") together.
        merged = {}
        for clean, group in groups.items():
            canonical = mapping[clean]
            entry = merged.setdefault(
                canonical, {"name": groups[canonical]["name"], "files": []})
            entry["files"].extend(group["files"])

        for clean, group in merged.items():
            artist = group["name"]
            print(f"Processing {artist}")

            first_file = group["files"][0] if group["files"] else None
            genres, _, matched = get_artist_genres_and_language(
                clean, file_path=first_file)

            # Fall back to existing file tags when external lookups return nothing
            if not genres and first_file:
                existing_genres, _ = _read_existing_tags(first_file)
                if existing_genres:
                    genres = sorted(existing_genres)
                    print(f"    No external genres found, using existing file tags: {genres}")

            category = classify(genres)
            print(f"    Genres: {genres} -> category: {category}")
            dest_dir = library / category
            dest_dir.mkdir(parents=True, exist_ok=True)

            for f in group["files"]:
                if category == "swing" and f.parent.parent == library / "swing":
                    # already in a BPM folder; leave it there
                    continue
                target = dest_dir / f.name
                if f.resolve() == target.resolve():
                    continue
                if target.exists():
                    print(f"  Skipping {f.name}: {target.name} already exists")
                    continue
                if not args.dry_run:
                    _set_artist_tag(f, artist)
                    shutil.move(str(f), str(target))
                    _prune_empty_dirs(f.parent, library)
                print(f"  {'Would move' if args.dry_run else 'Moved'} {f.name} -> {category}/")


def scan_library_main():
    """Scan library for artists with few songs, output a CSV for manual review."""
    parser = argparse.ArgumentParser(description="Scan library for artists with few songs.")
    parser.add_argument("library", help="Path to the music library root")
    parser.add_argument("-t", "--threshold", type=int, default=4,
                        help="Max song count to flag an artist (default: 4)")
    args = parser.parse_args()

    library = resolve_library_path(args.library)

    artists = _count_songs(library)

    sparse = {
        k: v
        for k, v in sorted(artists.items())
        if v["count"] < args.threshold
    }

    if not sparse:
        print(f"No artists with fewer than {args.threshold} songs found.")
        return

    csv_path = library / "artists_to_review.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["artist", "genre", "song_count", "path", "decision"])
        for info in sparse.values():
            if info["genre"] == "root":
                display_path = f"{library.name}/"
            else:
                display_path = f"{library.name}/{info['genre']}/"
            writer.writerow([info["display_name"], info["genre"], info["count"], display_path, ""])

    print(f"Found {len(sparse)} artists with fewer than {args.threshold} songs.")
    print(f"CSV written to {csv_path}")
    print("Fill the 'decision' column with 'explore' or 'remove'.")


def _count_songs(library):
    """Count songs per artist tag across the whole library."""
    artists = {}

    for f in audio_files(library):
        artist = artist_from_audio(f)
        if not artist:
            continue
        clean = normalize_artist(artist)
        if not clean:
            continue
        genre = _genre_of(f, library)
        info = artists.setdefault(
            clean, {"display_name": artist, "genre": genre, "count": 0})
        info["count"] += 1

    return artists


def _prune_empty_dirs(directory, root):
    while directory != root and not any(directory.iterdir()):
        directory.rmdir()
        directory = directory.parent


def _remove_artist_files(library, artist):
    """Delete every file tagged with ``artist`` and prune emptied folders."""
    clean = normalize_artist(artist)
    removed = 0
    for f in audio_files(library):
        tag = artist_from_audio(f)
        if not tag or normalize_artist(tag) != clean:
            continue
        f.unlink()
        removed += 1
        _prune_empty_dirs(f.parent, library)
    print(f"  Removed {removed} file(s) by {artist}")


def discover_from_library_main():
    """Process the review CSV — remove an artist's files or explore."""
    parser = argparse.ArgumentParser(description="Process artists_to_review.csv decisions.")
    parser.add_argument("csv", help="Path to the artists_to_review.csv file")
    args = parser.parse_args()
    process_csv(args.csv)


def process_csv(csv_path):
    csv_path = resolve_library_path(csv_path)
    library_root = csv_path.parent

    lines = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            lines.append(row)

    if not lines:
        print("CSV is empty.")
        return

    removes = [r for r in lines if r.get("decision", "").strip().lower() == "remove"]
    explores = [r for r in lines if r.get("decision", "").strip().lower() == "explore"]

    if removes:
        print(f"Processing {len(removes)} 'remove' decision(s)...")
        for row in removes:
            artist = row.get("artist", "")
            if not artist:
                continue
            _remove_artist_files(library_root, artist)

    if explores:
        print(f"Processing {len(explores)} 'explore' decision(s)...")
        for row in explores:
            artist = row.get("artist", "")
            recommend_top_tracks(artist)

    print("Done.")


def tag_library_genres_main():
    """Tag all audio files with top 3 MusicBrainz genres + language tag, verifying artist match."""
    parser = argparse.ArgumentParser(
        description="Tag all audio files in the library with top 3 MusicBrainz genres."
    )
    parser.add_argument("library", help="Path to the music library root")
    parser.add_argument("-n", "--dry-run", action="store_true",
                        help="Preview genres without writing tags")
    args = parser.parse_args()

    library = resolve_library_path(args.library)
    print(f"Library: {library}")
    print(f"Mode: {'dry-run (no changes)' if args.dry_run else 'live tagging'}")
    print()

    tag_library_genres(library, dry_run=args.dry_run)


def tag_library_metadata_main():
    """Fill missing album/year tags from MusicBrainz recordings."""
    parser = argparse.ArgumentParser(
        description="Tag all audio files with album and year from "
                    "MusicBrainz."
    )
    parser.add_argument("library", help="Path to the music library root")
    parser.add_argument("-n", "--dry-run", action="store_true",
                        help="Preview album/year without writing tags")
    args = parser.parse_args()

    library = resolve_library_path(args.library)
    print(f"Library: {library}")
    print(f"Mode: {'dry-run (no changes)' if args.dry_run else 'live tagging'}")
    print()

    tag_library_metadata(library, dry_run=args.dry_run)


def download_ytmusic_main():
    """Download audio from YouTube Music playlists as MP3."""
    parser = argparse.ArgumentParser(
        description="Download audio from YouTube Music playlists."
    )
    parser.add_argument(
        "urls",
        nargs="+",
        help="YouTube Music playlist URLs to download",
    )
    parser.add_argument(
        "--out",
        default=".",
        help="Output directory (default: current dir)",
    )
    args = parser.parse_args()

    from music_classifier.youtube import download_ytmusic_playlist
    download_ytmusic_playlist(args.urls, dest_dir=args.out)
