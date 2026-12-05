import csv
import sys
from unittest.mock import patch

from music_classifier import cli
from music_classifier.cli import (
    _artist_groups,
    _count_songs,
    _set_artist_tag,
    classify_organize_main,
    process_csv,
)


def _make_mp3(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")


def _run_cli(monkeypatch, library, tags, genre="rock"):
    """Run classify-organize with artist tags keyed by file name."""
    monkeypatch.setattr(cli, "artist_from_audio", lambda f: tags.get(f.name))
    monkeypatch.setattr(
        cli, "get_artist_genres_and_language",
        lambda name, file_path=None: ([genre], "english", True),
    )
    monkeypatch.setattr(sys, "argv", ["classify-organize", str(library)])
    classify_organize_main()


def _dirs_in(path):
    return sorted(p.name for p in path.iterdir() if p.is_dir())


# ---------------------------------------------------------------------------
# _artist_groups
# ---------------------------------------------------------------------------


class TestArtistGroups:
    def test_groups_files_by_normalized_tag(self, tmp_path, monkeypatch):
        a = tmp_path / "a.mp3"
        b = tmp_path / "b.mp3"
        c = tmp_path / "c.mp3"
        tags = {"a.mp3": "Pink Floyd", "b.mp3": "pink floyd", "c.mp3": None}
        monkeypatch.setattr(cli, "artist_from_audio", lambda f: tags[f.name])
        groups = _artist_groups([a, b, c])
        assert list(groups) == ["pink floyd"]
        assert groups["pink floyd"]["name"] == "Pink Floyd"
        assert groups["pink floyd"]["files"] == [a, b]

    def test_skips_empty_tag_and_junk_name(self, tmp_path, monkeypatch):
        a = tmp_path / "a.mp3"
        b = tmp_path / "b.mp3"
        monkeypatch.setattr(
            cli, "artist_from_audio",
            lambda f: "" if f.name == "a.mp3" else "soundtrack",
        )
        assert _artist_groups([a, b]) == {}


# ---------------------------------------------------------------------------
# classify_organize_main
# ---------------------------------------------------------------------------


class TestClassifyOrganize:
    def test_loose_file_goes_to_genre_folder(
            self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "song.mp3")
        _run_cli(monkeypatch, tmp_path, tags={"song.mp3": "Pink Floyd"})
        dest = tmp_path / "rock" / "song.mp3"
        assert dest.is_file()

    def test_file_already_in_genre_folder_is_left_alone(
            self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "rock" / "song.mp3")
        _run_cli(monkeypatch, tmp_path, tags={"song.mp3": "Pink Floyd"})
        assert (tmp_path / "rock" / "song.mp3").is_file()

    def test_old_artist_subfolder_is_flattened(
            self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "rock" / "Pink Floyd" / "song.mp3")
        _run_cli(monkeypatch, tmp_path, tags={"song.mp3": "Pink Floyd"})
        assert (tmp_path / "rock" / "song.mp3").is_file()
        assert not (tmp_path / "rock" / "Pink Floyd").exists()

    def test_fuzzy_duplicate_artists_go_to_one_genre_folder(
            self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "a.mp3")
        _make_mp3(tmp_path / "b.mp3")
        _run_cli(monkeypatch, tmp_path, tags={
            "a.mp3": "Green Day", "b.mp3": "Greenday"})
        assert (tmp_path / "rock" / "a.mp3").is_file()
        assert (tmp_path / "rock" / "b.mp3").is_file()
        assert _dirs_in(tmp_path) == ["rock"]

    def test_file_without_artist_tag_is_skipped(
            self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "song.mp3")
        _run_cli(monkeypatch, tmp_path, tags={"song.mp3": None})
        assert (tmp_path / "song.mp3").is_file()
        assert not (tmp_path / "rock").exists()

    def test_artist_tag_with_path_characters_creates_no_folders(
            self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "song.mp3")
        _run_cli(monkeypatch, tmp_path, tags={"song.mp3": "AC/DC"})
        assert (tmp_path / "rock" / "song.mp3").is_file()
        assert _dirs_in(tmp_path / "rock") == []

    def test_swing_file_goes_to_genre_root(self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "song.mp3")
        _run_cli(
            monkeypatch, tmp_path,
            tags={"song.mp3": "Count Basie"}, genre="swing")
        assert (tmp_path / "swing" / "song.mp3").is_file()

    def test_swing_file_in_bpm_folder_stays(
            self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "swing" / "140s" / "song.mp3")
        _run_cli(
            monkeypatch, tmp_path,
            tags={"song.mp3": "Count Basie"}, genre="swing")
        assert (tmp_path / "swing" / "140s" / "song.mp3").is_file()

    def test_name_collision_does_not_overwrite(
            self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "jazz_soul_rnb" / "song.mp3")
        _make_mp3(tmp_path / "rock" / "old" / "song.mp3")
        _run_cli(
            monkeypatch, tmp_path,
            tags={
                "song.mp3": "Pink Floyd",
            })
        moved = tmp_path / "rock" / "song.mp3"
        assert moved.is_file()
        # the second file kept its original path instead of being lost
        assert (tmp_path / "rock" / "old" / "song.mp3").is_file()


# ---------------------------------------------------------------------------
# _set_artist_tag
# ---------------------------------------------------------------------------


class TestSetArtistTag:
    @patch("music_classifier.cli.EasyID3")
    def test_updates_mp3_artist_tag(self, mock_easyid3, tmp_path):
        (tmp_path / "a.mp3").write_bytes(b"")
        _set_artist_tag(tmp_path / "a.mp3", "New Name")
        mock_easyid3.return_value.__setitem__.assert_called_once_with(
            "artist", "New Name")
        mock_easyid3.return_value.save.assert_called_once()

    @patch("music_classifier.cli.EasyID3")
    def test_skips_mp3_without_id3_header(self, mock_easyid3, tmp_path):
        from mutagen.id3 import ID3NoHeaderError
        (tmp_path / "a.mp3").write_bytes(b"")
        mock_easyid3.side_effect = ID3NoHeaderError
        _set_artist_tag(tmp_path / "a.mp3", "New Name")
        mock_easyid3.return_value.__setitem__.assert_not_called()

    @patch("mutagen.flac.FLAC")
    def test_updates_flac_artist_tag(self, mock_flac, tmp_path):
        (tmp_path / "a.flac").write_bytes(b"")
        _set_artist_tag(tmp_path / "a.flac", "New Name")
        mock_flac.return_value.__setitem__.assert_called_once_with(
            "ARTIST", ["New Name"])
        mock_flac.return_value.save.assert_called_once()


# ---------------------------------------------------------------------------
# _count_songs
# ---------------------------------------------------------------------------


class TestCountSongs:
    def test_counts_by_tag_and_genre(self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "rock" / "Some Artist" / "a.mp3")
        _make_mp3(tmp_path / "swing" / "140s" / "b.mp3")
        _make_mp3(tmp_path / "c.mp3")
        tags = {
            "a.mp3": "Some Artist",
            "b.mp3": "Some Artist",
            "c.mp3": "Another Artist",
        }
        monkeypatch.setattr(cli, "artist_from_audio", lambda f: tags[f.name])
        artists = _count_songs(tmp_path)
        assert artists["some artist"]["count"] == 2
        assert artists["some artist"]["genre"] == "rock"
        assert artists["another artist"]["count"] == 1
        assert artists["another artist"]["genre"] == "root"

    def test_skips_files_without_artist_tag(self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "a.mp3")
        monkeypatch.setattr(cli, "artist_from_audio", lambda f: None)
        assert _count_songs(tmp_path) == {}


# ---------------------------------------------------------------------------
# process_csv
# ---------------------------------------------------------------------------


class TestProcessCsv:
    def _write_csv(self, library, rows):
        path = library / "artists_to_review.csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f, fieldnames=["artist", "genre", "song_count", "path",
                               "decision"])
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_remove_deletes_files_tagged_with_artist(
            self, tmp_path, monkeypatch):
        _make_mp3(tmp_path / "rock" / "Artist" / "a.mp3")
        _make_mp3(tmp_path / "rock" / "Artist" / "b.mp3")
        _make_mp3(tmp_path / "rock" / "Other" / "c.mp3")
        tags = {"a.mp3": "Artist", "b.mp3": "Artist", "c.mp3": "Other"}
        monkeypatch.setattr(cli, "artist_from_audio", lambda f: tags[f.name])
        csv_path = self._write_csv(tmp_path, [{
            "artist": "Artist", "genre": "rock", "song_count": 2,
            "path": "lib/rock/Artist", "decision": "remove"}])

        process_csv(csv_path)

        assert not (tmp_path / "rock" / "Artist").exists()
        assert (tmp_path / "rock" / "Other" / "c.mp3").is_file()

    def test_explore_looks_up_artist(self, tmp_path, monkeypatch, capsys):
        csv_path = self._write_csv(tmp_path, [{
            "artist": "Artist", "genre": "rock", "song_count": 1,
            "path": "lib/rock/Artist", "decision": "explore"}])
        monkeypatch.setattr(
            cli, "recommend_top_tracks",
            lambda name: print(f"explored {name}"))
        process_csv(csv_path)
        assert "explored Artist" in capsys.readouterr().out
