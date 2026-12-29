"""Whose cover the ESP32 panel shows, and where it reads the address from.

Home Assistant publishes `entity_picture_local` only when a cover is reachable
from the internet. A cover that Music Assistant serves itself has its proxy
path in `entity_picture` and no `entity_picture_local` at all, and the panel
used to read that as a track with no cover. It is invisible to anybody whose
music comes from a streaming provider, which is why it is pinned here.

The other half is what a track without a cover looks like. The image buffer
keeps the last picture it decoded, so the previous track's cover has to be
hidden rather than left in place.

Asserted by reading the sources, like the other firmware tests: there is no
C++ test harness for a lambda in this repository.
"""

from __future__ import annotations

from pathlib import Path
import unittest

FIRMWARE = Path(__file__).parents[1] / "firmware"
UI = (FIRMWARE / "media-controller-ui.yaml").read_text(encoding="utf-8")
PAIRED = (FIRMWARE / "media-controller-paired.yaml").read_text(encoding="utf-8")

IMAGES = ("album_art_img", "album_art_circle", "album_art_cover")


def _script(source: str, name: str) -> str:
    """Return one script's block, from its id to the next id at that indent."""
    start = source.index(f"  - id: {name}\n")
    following = source.find("\n  - id: ", start + 1)
    return source[start : following if following != -1 else len(source)]


class AlbumArtAddressTests(unittest.TestCase):
    """The address comes from two attributes, in this order."""

    def setUp(self) -> None:
        self.parser = _script(PAIRED, "apply_player_payload")

    def test_the_local_path_is_preferred(self) -> None:
        local = self.parser.index('"entity_picture_local"')
        self.assertLess(local, self.parser.index('"entity_picture")'))

    def test_only_a_path_is_accepted_from_either(self) -> None:
        # ha_base is put in front of it, so a full address or a JSON null
        # would become a request to a host that does not exist.
        self.assertEqual(
            self.parser.count("art.empty() || art[0] != '/'"), 2
        )


class StaleCoverTests(unittest.TestCase):
    """A cover never outlives the track it belongs to."""

    def test_a_track_without_a_cover_fetches_nothing(self) -> None:
        loader = _script(UI, "ui_load_album_art")
        guard = loader.index('art == "None"')
        self.assertLess(guard, loader.index("loaded: false"))
        self.assertLess(loader.index("loaded: false"), loader.index(".update()"))

    def test_every_layout_is_updated(self) -> None:
        sync = _script(UI, "ui_sync_album_art")
        for image in IMAGES:
            self.assertIn(f"id({image})", sync)

    def test_both_sources_report_success_and_failure(self) -> None:
        for source in ("album_art", "album_art_small"):
            start = UI.index(f"    id: {source}\n    format:")
            finished = UI.index("on_download_finished:", start)
            failed = UI.index("on_error:", finished)
            self.assertIn("loaded: true", UI[finished:failed])
            self.assertIn("loaded: false", UI[failed : failed + 250])


if __name__ == "__main__":
    unittest.main()
