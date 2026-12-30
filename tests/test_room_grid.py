"""Tests for the room grid component, compiled for a computer and run.

What a panel does with an arrangement is C++, and most of what can go wrong
with it cannot be read off the source: a stored blob another build wrote, a
backup document of the other board, a panel turned while its editor is open.
So the real component is compiled against the stand-ins in `tests/host/` and
driven through the routes its editor uses.

That needs a C++ compiler and the ArduinoJson that ESPHome fetches for any
firmware build. Where either is missing those tests are skipped and say so;
the ones that only read the sources always run.
"""

from __future__ import annotations

import glob
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

REPO = Path(__file__).parents[1]
COMPONENT = REPO / "components" / "media_controller_grid"
HOST = Path(__file__).parent / "host"
PAIRED = REPO / "firmware" / "media-controller-paired.yaml"

# What the component includes, every one of which is `esphome_host.h` here.
HEADERS = (
    "esphome/core/component.h",
    "esphome/core/defines.h",
    "esphome/core/helpers.h",
    "esphome/core/log.h",
    "esphome/core/preferences.h",
    "esphome/components/json/json_util.h",
    "esphome/components/network/util.h",
    "esphome/components/web_server_base/web_server_base.h",
)

VSWHERE = Path(
    os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"),
    "Microsoft Visual Studio/Installer/vswhere.exe",
)


class HostUnavailable(Exception):
    """This machine cannot compile the component."""


def _arduino_json() -> Path:
    """Return the ArduinoJson an ESPHome build has already fetched."""
    candidates = [os.environ.get("ARDUINOJSON", "")]
    candidates += glob.glob(
        str(REPO / "firmware/.esphome/build/*/managed_components"
                   "/bblanchon__arduinojson/src")
    )
    for candidate in candidates:
        if candidate and (Path(candidate) / "ArduinoJson.h").is_file():
            return Path(candidate)
    raise HostUnavailable(
        "ArduinoJson was not found; compile any firmware here once, or name "
        "its src directory in ARDUINOJSON"
    )


def _visual_studio() -> Path | None:
    if not VSWHERE.is_file():
        return None
    found = subprocess.run(
        [str(VSWHERE), "-latest", "-products", "*", "-property",
         "installationPath"],
        capture_output=True, text=True, check=False,
    ).stdout.strip()
    script = Path(found) / "VC/Auxiliary/Build/vcvars64.bat"
    return script if found and script.is_file() else None


def build_panel(target: Path, defines: dict[str, str],
                component: Path = COMPONENT) -> Path:
    """Compile the component with its driver and return the program."""
    arduino_json = _arduino_json()
    include = target / "include"
    for header in HEADERS:
        path = include / header
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#include "esphome_host.h"\n', encoding="utf-8")
    program = target / "panel.exe"
    sources = [str(HOST / "room_grid_panel.cpp"),
               str(component / "media_controller_grid.cpp")]
    includes = [str(include), str(HOST), str(component), str(arduino_json)]

    compiler = next(
        (found for name in (os.environ.get("CXX"), "g++", "clang++")
         if name and (found := shutil.which(name))),
        None,
    )
    if compiler is not None:
        command = [compiler, "-std=c++20", "-w", "-o", str(program)]
        command += [f"-D{name}={value}" for name, value in defines.items()]
        command += [f"-I{path}" for path in includes[:-1]]
        command += [f"-isystem{includes[-1]}", *sources]
        built = subprocess.run(command, capture_output=True, text=True,
                               cwd=target, check=False)
    elif (script := _visual_studio()) is not None:
        lines = ["@echo off", f'call "{script}" >nul', "cl /nologo /std:c++20"
                 " /utf-8 /EHsc /w"
                 + "".join(f" /D{name}={value}"
                           for name, value in defines.items())
                 + "".join(f' /I"{path}"' for path in includes)
                 + "".join(f' "{path}"' for path in sources)
                 + f' /Fe"{program}"']
        batch = target / "build.cmd"
        batch.write_text("\n".join(lines) + "\n", encoding="utf-8")
        built = subprocess.run(["cmd", "/c", str(batch)], capture_output=True,
                               text=True, cwd=target, check=False,
                               errors="replace")
    else:
        raise HostUnavailable("no C++ compiler was found")
    if built.returncode != 0 or not program.is_file():
        raise AssertionError(
            f"The component did not compile:\n{built.stdout}{built.stderr}"
        )
    return program


class PanelProcess:
    """One panel, alive for as long as the program is."""

    def __init__(self, program: Path) -> None:
        self._process = subprocess.Popen(
            [str(program)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1,
        )

    def close(self) -> None:
        self._process.communicate(timeout=10)

    def command(self, line: str) -> list[str]:
        """Give one command and return everything that came out of it."""
        assert self._process.stdin and self._process.stdout
        self._process.stdin.write(line + "\n")
        self._process.stdin.flush()
        said = []
        while (answer := self._process.stdout.readline().rstrip("\r\n")) \
                != "done":
            if self._process.poll() is not None and not answer:
                raise AssertionError(f"The panel died on: {line[:200]}")
            said.append(answer)
        return said

    def get(self, path: str) -> tuple[int, str]:
        return self._answer(self.command(f"get {path}"))

    def post(self, path: str, body: object) -> tuple[int, str]:
        text = body if isinstance(body, str) else json.dumps(body)
        self.said = self.command(f"post {path} {text}")
        return self._answer(self.said)

    @staticmethod
    def _answer(said: list[str]) -> tuple[int, str]:
        for line in said:
            if re.match(r"\d{3} ", line):
                return int(line[:3]), line[4:]
        raise AssertionError(f"No answer in {said}")

    def flash(self) -> dict[str, bytes]:
        """Return what is stored, by preference key."""
        return {
            line[:8]: bytes.fromhex(line[9:]) for line in self.command("flash")
        }


# ------------------------------------------------------------- the two boards

SQUARE: dict[str, str] = {}
WAVESHARE = {
    "HOST_COLUMNS": "10",
    "HOST_ROWS": "6",
    "HOST_CELL": "80",
    "HOST_PORTRAIT": "6,10",
    "MEDIA_CONTROLLER_GRID_MAX_CARDS": "60",
}

# The preference keys, as ESPHome hashes their names. The first is the one
# every 480x480 panel in the field has its arrangement under.
KEY = "5e766483"


def rid(index: int) -> str:
    return f"{0xA0000000 + index:08x}"


def registry(*indices: int) -> str:
    """Return a config payload with these elements in it."""
    return "registry " + json.dumps({"entities": [
        {"rid": rid(i), "entity": f"light.item_{i}", "name": f"Лампа {i}",
         "domain": "light", "icon": "", "controls": ["toggle"]}
        for i in indices
    ]})


def card(index: int, x: int, y: int, w: int = 1, h: int = 1) -> dict:
    return {"x": x, "y": y, "w": w, "h": h, "rid": rid(index)}


def compact(document: dict) -> str:
    return json.dumps(document, separators=(",", ":"))


class HostCase(unittest.TestCase):
    """A test that drives the compiled component."""

    defines: dict[str, str]
    program: Path

    @classmethod
    def setUpClass(cls) -> None:
        if cls is HostCase:
            raise unittest.SkipTest("the base of the others")
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        try:
            cls.program = build_panel(Path(directory.name), cls.defines)
        except HostUnavailable as reason:
            raise unittest.SkipTest(str(reason)) from None

    def setUp(self) -> None:
        self.panel = PanelProcess(self.program)
        self.addCleanup(self.panel.close)
        self.panel.command("listen")

    def layout(self) -> dict:
        code, body = self.panel.get("/api/layout")
        self.assertEqual(code, 200)
        return json.loads(body)

    def rids(self) -> list[str]:
        return [placed["rid"] for placed in self.layout()["cards"]]

    def restore(self, document: str) -> tuple[dict, list[str]]:
        """Restore a document and return how the panel says that ended."""
        self.panel.post("/api/layout/restore", {})
        said = self.panel.command(f"restored {document}")
        return json.loads(self.panel.get("/api/entities")[1])["restore"], said


class SquarePanelTests(HostCase):
    """The 480x480 panel: nothing about it may move.

    The expected values are written out rather than derived, because a panel
    that is already on a wall holds them. They were taken from the component
    as it was before it knew of a second board.
    """

    defines = SQUARE

    def test_the_stored_layout_keeps_its_key_and_its_bytes(self) -> None:
        self.panel.command(registry(1, 2))
        self.panel.post("/api/layout", {"v": 1, "cards": [
            card(1, 0, 0, 3, 2), {**card(2, 7, 7), "icon": "ac"}]})
        flash = self.panel.flash()
        self.assertEqual(list(flash), [KEY])
        self.assertEqual(
            flash[KEY],
            bytes([1, 8, 8, 2])
            + struct.pack("<IBBBB", 0xA0000001, 0x00, 0x32, 0, 0)
            + struct.pack("<IBBBB", 0xA0000002, 0x77, 0x11, 4, 0)
            + bytes(62 * 8),
        )

    def test_the_answers_name_no_orientation_and_no_measures(self) -> None:
        self.panel.command(registry(1))
        self.assertEqual(
            self.panel.get("/api/layout")[1],
            '{"v":1,"cols":8,"rows":8,"cards":'
            '[{"x":0,"y":0,"w":2,"h":2,"rid":"a0000001"}]}',
        )
        entities = json.loads(self.panel.get("/api/entities")[1])
        self.assertEqual(entities["grid"], {"cols": 8, "rows": 8})

    def test_an_old_backup_restores_unchanged(self) -> None:
        document = compact({"v": 1, "cols": 8, "rows": 8, "cards": [
            card(1, 0, 0, 2, 2), {**card(2, 2, 0, 1, 3), "icon": "ac"},
            # Its element was removed since. This panel has always kept it.
            card(9, 3, 3, 5, 5)]})
        self.panel.command(registry(1, 2))
        outcome, said = self.restore(document)
        self.assertEqual(outcome["state"], "ok")
        self.assertIn("redraw", said)
        self.assertFalse([line for line in said if line.startswith("backup")])
        self.assertEqual(self.panel.get("/api/layout")[1], document)

    def test_the_backup_is_the_layout_itself(self) -> None:
        self.panel.command(registry(1))
        self.panel.post("/api/layout", {"v": 1, "cards": [card(1, 4, 4)]})
        self.assertIn("backup " + self.panel.get("/api/layout")[1],
                      self.panel.said)

    def test_elements_come_and_go_without_moving_a_card(self) -> None:
        self.panel.command(registry(1, 2))
        before = self.panel.flash()
        self.panel.command(registry(2, 3))
        self.assertEqual(self.rids(), [rid(1), rid(2)])
        self.assertEqual(self.panel.flash(), before)

    def test_the_other_boards_backup_is_refused(self) -> None:
        self.panel.command(registry(1))
        before = self.panel.get("/api/layout")
        outcome, said = self.restore(compact({
            "v": 1, "cols": 10, "rows": 6, "cards": [card(1, 3, 3)],
            "portrait": {"cols": 6, "rows": 10, "cards": []}}))
        self.assertEqual(outcome["state"], "failed")
        self.assertIn("10x6", outcome["message"])
        self.assertIn("8x8", outcome["message"])
        self.assertEqual(said, [])
        self.assertEqual(self.panel.get("/api/layout"), before)


class TwoArrangementTests(HostCase):
    """A panel that is not square, and is arranged once for each way up."""

    defines = WAVESHARE

    def turn(self, orientation: str) -> list[str]:
        return self.panel.command(f"turn {orientation}")

    def save(self, *cards: dict) -> dict:
        """Save the arrangement on screen; return the document backed up."""
        code, body = self.panel.post("/api/layout", {
            "v": 1, "orientation": self.layout()["orientation"],
            "cards": list(cards)})
        self.assertEqual(code, 200, body)
        return json.loads(next(line[7:] for line in self.panel.said
                               if line.startswith("backup ")))

    def test_each_way_up_has_its_own_grid(self) -> None:
        self.panel.command(registry(1))
        landscape = self.layout()
        self.assertEqual((landscape["cols"], landscape["rows"],
                          landscape["orientation"]), (10, 6, "landscape"))
        self.turn("portrait")
        portrait = self.layout()
        self.assertEqual((portrait["cols"], portrait["rows"],
                          portrait["orientation"]), (6, 10, "portrait"))
        self.assertEqual(
            json.loads(self.panel.get("/api/entities")[1])["grid"],
            {"cols": 6, "rows": 10, "orientation": "portrait", "cell": 80,
             "text": 20, "value": 38, "large_value": 46},
        )

    def test_a_new_element_gets_a_place_in_both(self) -> None:
        self.panel.command(registry(1))
        self.save(card(1, 0, 0, 10, 5))
        self.panel.command(registry(1, 2))
        # The first free place, and a single cell where two do not fit.
        self.assertEqual(self.layout()["cards"][1], card(2, 0, 5))
        self.turn("portrait")
        self.assertEqual(self.layout()["cards"][1], card(2, 2, 0, 2, 2))

    def test_a_removed_element_leaves_both(self) -> None:
        self.panel.command(registry(1, 2))
        self.panel.command(registry(2))
        self.assertEqual(self.rids(), [rid(2)])
        self.turn("portrait")
        self.assertEqual(self.rids(), [rid(2)])

    def test_the_last_element_can_be_removed_while_the_panel_is_off(
        self,
    ) -> None:
        self.panel.command(registry(1))
        self.panel.command("boot")
        self.panel.command(registry())
        self.assertEqual(self.rids(), [])
        self.turn("portrait")
        self.assertEqual(self.rids(), [])

    def test_a_payload_without_a_registry_removes_nothing(self) -> None:
        self.panel.command(registry(1))
        for payload in ("{}", "", "[]", '{"entities":null}'):
            self.panel.command(f"registry {payload}")
            self.assertEqual(self.rids(), [rid(1)], payload)

    def test_a_card_taken_off_the_page_stays_off(self) -> None:
        """Also after a restart, and when another element arrives."""
        self.panel.command(registry(1, 2))
        self.save(card(1, 0, 0))
        self.panel.command("boot")
        self.panel.command(registry(1, 2, 3))
        self.assertEqual(self.rids(), [rid(1), rid(3)])
        self.turn("portrait")
        self.assertEqual(self.rids(), [rid(1), rid(2), rid(3)])

    def test_a_full_grid_leaves_the_rest_to_the_editor(self) -> None:
        self.panel.command(registry(*range(60)))
        self.assertEqual(len(self.rids()), 15)
        self.panel.command(registry(*range(61)))
        self.assertEqual(len(self.rids()), 15)

    def test_what_nobody_asked_for_is_not_backed_up(self) -> None:
        """A wiped panel fills itself before anybody can press Restore."""
        said = self.panel.command(registry(1, 2))
        self.assertEqual(said, ["changed"])

    def test_both_survive_a_restart(self) -> None:
        self.panel.command(registry(1))
        self.save(card(1, 9, 5))
        self.turn("portrait")
        self.save(card(1, 5, 9))
        self.panel.command("boot")
        self.assertEqual(self.layout()["cards"], [card(1, 9, 5)])
        self.turn("portrait")
        self.assertEqual(self.layout()["cards"], [card(1, 5, 9)])
        self.assertEqual({len(blob) for blob in self.panel.flash().values()},
                         {4 + 60 * 8, 4 + 60 * 4})

    def test_only_a_quarter_turn_redraws(self) -> None:
        self.assertEqual(self.turn("landscape"), ["unchanged"])
        self.assertEqual(self.turn("portrait"), ["redraw", "changed"])
        self.assertEqual(self.turn("portrait"), ["unchanged"])

    def test_a_turn_before_the_page_exists_only_chooses(self) -> None:
        self.panel.command("boot")
        self.assertEqual(self.turn("portrait"), ["changed"])
        self.assertEqual(self.layout()["orientation"], "portrait")

    def test_a_page_from_before_the_turn_cannot_save(self) -> None:
        self.panel.command(registry(1))
        document = {**self.layout(), "cards": [card(1, 9, 5)]}
        self.turn("portrait")
        before = self.panel.flash()
        code, body = self.panel.post("/api/layout", document)
        self.assertEqual(code, 409)
        self.assertIn("portrait now", json.loads(body)["error"])
        self.assertEqual(self.panel.flash(), before)

    def test_a_document_has_to_name_an_orientation(self) -> None:
        code, body = self.panel.post("/api/layout", {"v": 1, "cards": []})
        self.assertEqual(code, 400)
        self.assertIn("orientation", json.loads(body)["error"])

    def test_a_turn_after_the_answer_does_not_misfile_the_save(self) -> None:
        """The answer and the write are two moments, on two tasks."""
        self.panel.command(registry(1))
        document = {**self.layout(), "cards": [card(1, 5, 5)]}
        self.panel.command("hold on")
        self.assertEqual(self.panel.post("/api/layout", document)[0], 200)
        self.turn("portrait")
        self.assertNotIn("redraw", self.panel.command("hold off"))
        self.assertEqual(self.layout()["cards"], [card(1, 0, 0, 2, 2)])
        self.turn("landscape")
        self.assertEqual(self.layout()["cards"], [card(1, 5, 5)])

    def test_the_backup_holds_both_and_restores_both(self) -> None:
        self.panel.command(registry(1, 2))
        self.save(card(1, 9, 5), card(2, 0, 0, 4, 4))
        self.turn("portrait")
        document = self.save(card(2, 5, 9))
        self.assertEqual(document, {
            "v": 1, "cols": 10, "rows": 6,
            "cards": [card(1, 9, 5), card(2, 0, 0, 4, 4)],
            "portrait": {"cols": 6, "rows": 10, "cards": [card(2, 5, 9)]},
        })
        self.save()
        self.turn("landscape")
        self.save()
        outcome, said = self.restore(compact(document))
        self.assertEqual(outcome["state"], "ok")
        self.assertEqual(said.count("redraw"), 1)
        self.assertEqual(self.layout()["cards"], document["cards"])
        self.turn("portrait")
        self.assertEqual(self.layout()["cards"], document["portrait"]["cards"])

    def test_a_restore_does_not_bring_back_a_removed_element(self) -> None:
        self.panel.command(registry(1))
        document = {"v": 1, "cols": 10, "rows": 6,
                    "cards": [card(1, 0, 0), card(9, 1, 0)],
                    "portrait": {"cols": 6, "rows": 10,
                                 "cards": [card(9, 0, 0)]}}
        self.assertEqual(self.restore(compact(document))[0]["state"], "ok")
        self.assertEqual(self.rids(), [rid(1)])
        self.turn("portrait")
        self.assertEqual(self.rids(), [])

    def test_backups_it_cannot_use_change_nothing(self) -> None:
        self.panel.command(registry(1))
        before = self.panel.flash()
        portrait = {"cols": 6, "rows": 10, "cards": []}
        landscape = {"v": 1, "cols": 10, "rows": 6, "cards": []}
        for name, document in {
            "the 480x480 panel's": {"v": 1, "cols": 8, "rows": 8,
                                    "cards": [card(1, 0, 0)]},
            "the tablet's": {"v": 1, "cols": 10, "rows": 14, "cards": []},
            "half of one": landscape,
            "the wrong second half": {**landscape, "portrait": {
                **portrait, "rows": 14}},
            "a second half of another kind": {**landscape, "portrait": []},
            "a later version": {**landscape, "v": 2, "portrait": portrait},
        }.items():
            with self.subTest(name):
                outcome, said = self.restore(compact(document))
                self.assertEqual(outcome["state"], "failed")
                self.assertTrue(outcome["message"])
                self.assertEqual(said, [])
                self.assertEqual(self.panel.flash(), before)

    def test_an_icon_belongs_to_the_card_and_not_to_a_place(self) -> None:
        self.panel.command(registry(1))
        document = self.save({**card(1, 0, 0), "icon": "ac"})
        self.assertEqual(document["cards"], [card(1, 0, 0)])


class ConfigurationTests(unittest.TestCase):
    """What the YAML says about the grid, read as text."""

    def test_the_page_takes_its_geometry_from_the_component(self) -> None:
        script = PAIRED.read_text(encoding="utf-8")
        script = script[script.index("- id: rebuild_room_grid"):
                        script.index("- id: refresh_room_cards")]
        code = "\n".join(line for line in script.splitlines()
                         if not line.lstrip().startswith("//"))
        self.assertNotRegex(code, r"\* 60\b")
        # An offset that is not made of a line height has to be scaled.
        for call in re.findall(r"lv_obj_align\((.*?)\);", code, re.S):
            offset = call.split(",")[-1]
            self.assertNotRegex(re.sub(r"px\(.*\)", "", offset, flags=re.S),
                                r"[1-9]", call)

    def test_the_480x480_panel_is_what_the_component_defaults_to(self) -> None:
        source = (COMPONENT / "__init__.py").read_text(encoding="utf-8")
        for option, default in (("COLUMNS", 8), ("ROWS", 8), ("CELL", 60)):
            self.assertRegex(
                source, rf"cv\.Optional\(CONF_{option}, default={default}\)")
        block = PAIRED.read_text(encoding="utf-8")
        block = block[block.index("\nmedia_controller_grid:"):]
        block = block[:block.index("\n# ----")]
        self.assertNotRegex(block, r"(?m)^  (columns|rows|cell|portrait):")

    def test_a_board_with_its_own_grid_fills_its_screen(self) -> None:
        for board in (REPO / "firmware" / "boards").glob("*.yaml"):
            text = board.read_text(encoding="utf-8")
            if "\nmedia_controller_grid:" not in text:
                continue
            with self.subTest(board.name):
                block = text[text.index("\nmedia_controller_grid:"):]
                block = block[:block.index("\n# ----")]
                sizes = [int(n) for n in re.findall(
                    r"(?m)^ +(?:columns|rows|cell): (\d+)$", block)]
                columns, rows, cell, p_columns, p_rows = sizes
                width = int(re.search(r"(?m)^ +width: (\d+)$", text)[1])
                height = int(re.search(r"(?m)^ +height: (\d+)$", text)[1])
                self.assertEqual((columns * cell, rows * cell),
                                 (width, height))
                self.assertEqual((p_columns * cell, p_rows * cell),
                                 (height, width))
                previews = COMPONENT / "previews" / re.search(
                    r"(?m)^  previews: (\S+)$", block)[1]
                self.assertEqual(
                    sorted(path.name for path in previews.glob("*.png")),
                    sorted(f"{skin}-{way}.png"
                           for skin in ("classic", "minimal_ring",
                                        "cover_card")
                           for way in ("landscape", "portrait")))


if __name__ == "__main__":
    unittest.main()
