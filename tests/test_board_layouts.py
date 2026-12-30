"""Check the layout tables of a board that is not the 480x480 one.

A board file places every widget of the interface from two tables inside its
`ui_apply_layout` script, one for each orientation. A wrong number there
compiles, and shows only on a panel that is on a wall: a button half off the
screen also makes its page scroll, which takes the swipes away. So the tables
are read here as text and checked as rectangles.

Nothing outside the standard library is imported, because that is all the test
workflow installs.
"""

from __future__ import annotations

import itertools
import re
import unittest
from pathlib import Path

FIRMWARE = Path(__file__).resolve().parents[1] / "firmware"
INTERFACE = (FIRMWARE / "media-controller-ui.yaml").read_text(encoding="utf-8")
PAIRED = (FIRMWARE / "media-controller-paired.yaml").read_text(encoding="utf-8")
BOARD = (FIRMWARE / "boards" / "waveshare-s3-touch-lcd-4.3.yaml").read_text(
    encoding="utf-8"
)

SCREENS = {"landscape": (800, 480), "portrait": (480, 800)}

# 217 pixels per inch: 64 of them are 7.5 mm, about what 50 are on the first
# board.
MINIMUM_TOUCH = 64
MINIMUM_SKIP = 80
MINIMUM_PLAY = 96

# Pages that have to have every widget in the tables, and the file each is in.
PAGES = {
    "page_player": INTERFACE,
    "page_player_minimal": INTERFACE,
    "page_player_cover": INTERFACE,
    "page_playlists": INTERFACE,
    "page_queue": INTERFACE,
    "page_pairing": PAIRED,
    "page_updating": PAIRED,
}

# In no table on purpose. Besides these, a widget inside a placed one may be
# left out when it is centred in it, because then it follows its parent.
UNTOUCHED = {
    "progress_dot_m": "ui_sync_progress keeps it on the end of the ring",
}

# page_switches is in neither list: the firmware points room_page_index at
# page_room_grid when it starts, so those four buttons are never shown. The
# room grid lays itself out.

# What may lie on what. Everything else on a page is apart.
STACKED = {
    "album_art_img": {"progress_arc"},
    "progress_arc_m": {"art_clip_m"},
    "btn_decoration": {"lbl_title", "lbl_artist", "lbl_volume"},
}

COVERS = {"album_art_img", "progress_arc", "progress_arc_m", "art_clip_m", "art_clip_c"}

WIDGET = re.compile(
    r"^( *)- (arc|bar|button|image|label|obj|roller|slider):\n((?: *#.*\n)*) *id: (\w+)$"
    r"|^( *)- (arc|bar|button|image|label|obj|roller|slider):$",
    re.MULTILINE,
)
TABLE = re.compile(r"constexpr Row (\w+)\[\] = \{\n(.*?)\n\s*\};", re.DOTALL)
ROW = re.compile(
    r"\{&(?:id\()?(\w+)\)?, (\d+), (\d+), (\d+), (\d+)(?:, (\w+))?\},"
)

# A table names a widget by its id, or by a variable set from one just above.
VARIABLES = dict(re.findall(r"^ *(\w+) = id\((\w+)\)->obj;$", BOARD, re.MULTILINE))


class Row:
    """One line of a table: a widget, its box, and the font of its text."""

    def __init__(self, match: tuple[str, ...]) -> None:
        self.name = VARIABLES.get(match[0], match[0])
        self.x, self.y, self.width, self.height = map(int, match[1:5])
        self.font = match[5] or None

    @property
    def box(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.x + self.width, self.y + self.height

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.width / 2, self.y + self.height / 2


def overlap(first, second) -> bool:
    return (
        first[0] < second[2]
        and second[0] < first[2]
        and first[1] < second[3]
        and second[1] < first[3]
    )


def inside(inner, outer) -> bool:
    return (
        outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and inner[2] <= outer[2]
        and inner[3] <= outer[3]
    )


def read_tables() -> dict[str, list[Row]]:
    return {
        name: [Row(match) for match in ROW.findall(body)]
        for name, body in TABLE.findall(BOARD)
    }


def read_page(page: str) -> dict[str, dict]:
    """Return every widget of one page: its parent, and its own YAML."""
    source = PAGES[page]
    start = source.index(f"    - id: {page}\n")
    end = re.compile(r"^(?:    - id: \w+|\S.*)$", re.MULTILINE).search(
        source, start + 1
    )
    text = source[start : end.start() if end else len(source)]

    widgets, stack = {}, []
    found = list(WIDGET.finditer(text))
    for index, match in enumerate(found):
        indent = len(match[1] if match[1] is not None else match[5])
        name = match[4] or f"{page} {match[6]} at {match.start()}"
        while stack and stack[-1][0] >= indent:
            stack.pop()
        finish = found[index + 1].start() if index + 1 < len(found) else len(text)
        widgets[name] = {
            "parent": stack[-1][1] if stack else None,
            "yaml": text[match.start() : finish],
        }
        stack.append((indent, name))
    return widgets


def setting(yaml: str, key: str) -> int:
    return int(re.search(rf"^ *{key}: (-?\d+)$", yaml, re.MULTILINE)[1])


def board_widget(name: str) -> str:
    """Return what the board file overrides on one widget."""
    text = BOARD.split(f"id: !extend {name}\n", 1)[1]
    return re.split(r"^ *- ", text, maxsplit=1, flags=re.MULTILINE)[0]


class BoardLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tables = read_tables()
        cls.pages = {page: read_page(page) for page in PAGES}
        cls.home = {
            name: page for page, widgets in cls.pages.items() for name in widgets
        }

    def rows(self):
        for orientation, rows in self.tables.items():
            for row in rows:
                yield orientation, row

    def layers(self):
        """Yield what is on the glass together: a page, or a page's overlay."""
        for orientation, rows in self.tables.items():
            for page, widgets in self.pages.items():
                on_page = [row for row in rows if self.home.get(row.name) == page]
                yield orientation, page, [
                    row
                    for row in on_page
                    if row.name != "overlay_more"
                    and widgets[row.name]["parent"] != "overlay_more"
                ]
                yield orientation, page + " overlay", [
                    row
                    for row in on_page
                    if widgets[row.name]["parent"] == "overlay_more"
                ]

    def slider_touch(self, row: Row) -> tuple[int, int, int, int]:
        reach = setting(board_widget(row.name), "ext_click_area")
        left, top, right, bottom = row.box
        return left - reach, top - reach, right + reach, bottom + reach

    def test_the_tables_were_read(self) -> None:
        # Every line of a table has to match ROW, or the other checks would
        # pass over the ones that do not.
        self.assertEqual(set(self.tables), set(SCREENS))
        for name, body in TABLE.findall(BOARD):
            lines = [
                line
                for line in body.splitlines()
                if line.strip() and not line.strip().startswith("//")
            ]
            self.assertEqual(len(lines), len(self.tables[name]), name)
            self.assertGreater(len(lines), 50)

    def test_both_tables_place_the_same_widgets_once(self) -> None:
        names = {
            orientation: [row.name for row in rows]
            for orientation, rows in self.tables.items()
        }
        for orientation, listed in names.items():
            self.assertEqual(len(listed), len(set(listed)), orientation)
        self.assertEqual(set(names["landscape"]), set(names["portrait"]))

    def test_every_row_is_a_widget_of_a_page(self) -> None:
        # Coordinates count from the parent, so they are screen coordinates
        # only while the parent is a page or fills the screen from its corner.
        for orientation, row in self.rows():
            with self.subTest(orientation=orientation, widget=row.name):
                self.assertIn(row.name, self.home)
                parent = self.pages[self.home[row.name]][row.name]["parent"]
                self.assertIn(parent, (None, "overlay_more"))
        for orientation, rows in self.tables.items():
            overlay = next(row for row in rows if row.name == "overlay_more")
            self.assertEqual(overlay.box, (0, 0, *SCREENS[orientation]))

    def test_every_widget_is_placed_or_left_alone_on_purpose(self) -> None:
        placed = {row.name for row in self.tables["landscape"]}
        self.assertFalse(placed & set(UNTOUCHED))
        for page, widgets in self.pages.items():
            self.assertGreater(len(widgets), 2, page)
            for name, widget in widgets.items():
                if name in placed or name in UNTOUCHED:
                    continue
                with self.subTest(page=page, widget=name):
                    self.assertIsNotNone(widget["parent"], "in no table")
                    self.assertRegex(widget["yaml"], r"(?m)^ *align: CENTER$")
        for name in UNTOUCHED:
            self.assertIn(name, self.home)

    def test_every_row_is_on_the_screen(self) -> None:
        for orientation, row in self.rows():
            with self.subTest(orientation=orientation, widget=row.name):
                self.assertTrue(inside(row.box, (0, 0, *SCREENS[orientation])))

    def test_nothing_overlaps(self) -> None:
        for orientation, layer, rows in self.layers():
            for first, second in itertools.combinations(rows, 2):
                if second.name in STACKED.get(first.name, ()):
                    self.assertTrue(
                        inside(second.box, first.box), (orientation, second.name)
                    )
                    continue
                with self.subTest(
                    orientation=orientation,
                    layer=layer,
                    widgets=(first.name, second.name),
                ):
                    self.assertFalse(overlap(first.box, second.box))

    def test_controls_are_beside_the_cover(self) -> None:
        for orientation, row in self.rows():
            if self.home[row.name] not in (
                "page_player",
                "page_player_minimal",
                "page_player_cover",
            ):
                continue
            page = self.pages[self.home[row.name]]
            if row.name == "overlay_more" or page[row.name]["parent"]:
                continue
            with self.subTest(orientation=orientation, widget=row.name):
                square = (0, 0, 480, 480)
                if row.name in COVERS:
                    self.assertTrue(inside(row.box, square))
                else:
                    self.assertFalse(overlap(row.box, square))

    def test_touch_targets_are_large_enough(self) -> None:
        for orientation, row in self.rows():
            if not row.name.startswith("btn_") or row.name == "btn_decoration":
                continue
            minimum = MINIMUM_TOUCH
            if row.name.startswith("btn_play_pause"):
                minimum = MINIMUM_PLAY
            elif row.name.startswith(("btn_prev", "btn_next")):
                minimum = MINIMUM_SKIP
            with self.subTest(orientation=orientation, widget=row.name):
                self.assertGreaterEqual(min(row.width, row.height), minimum)

    def test_the_slider_can_be_touched_and_takes_no_other_touch(self) -> None:
        # The two buttons beside it are brought in front of it, so they alone
        # may reach into its margin.
        for name in ("btn_vol_down_c", "btn_vol_up_c"):
            self.assertIn(f"lv_obj_move_foreground(id({name}));", BOARD)
        for orientation, _, rows in self.layers():
            slider = next((r for r in rows if r.name == "slider_volume_c"), None)
            if slider is None:
                continue
            touch = self.slider_touch(slider)
            self.assertGreaterEqual(touch[3] - touch[1], MINIMUM_TOUCH)
            for row in rows:
                if row.name.startswith("btn_") and "_vol_" not in row.name:
                    with self.subTest(orientation=orientation, widget=row.name):
                        self.assertFalse(overlap(row.box, touch))

    def test_a_ring_and_its_disc_share_a_centre(self) -> None:
        for orientation, rows in self.tables.items():
            by_name = {row.name: row for row in rows}
            ring, disc = by_name["progress_arc_m"], by_name["art_clip_m"]
            self.assertEqual(ring.center, disc.center, orientation)
            for row in (ring, disc, by_name["progress_arc"], by_name["art_clip_c"]):
                self.assertEqual(row.width, row.height, (orientation, row.name))

    def test_a_cover_is_downloaded_at_the_size_it_is_drawn(self) -> None:
        # An image LVGL has to scale comes out striped; see "Home layouts" in
        # the header of the interface.
        small = re.search(
            r"id: !extend album_art_small\n *resize: (\d+)x(\d+)", BOARD
        )
        side = (int(small[1]), int(small[2]))
        for orientation, row in self.rows():
            if row.name in ("art_clip_m", "art_clip_c"):
                self.assertEqual((row.width, row.height), side, orientation)
            if row.name == "album_art_img":
                self.assertEqual((row.width, row.height), (480, 480), orientation)

    def test_a_label_is_as_tall_as_its_font(self) -> None:
        sizes = {
            name: int(size)
            for name, size in re.findall(
                r"id: !extend (roboto_\d+)\n *size: (\d+)", BOARD
            )
        }
        # The enum and the array it is an index into, in the same order.
        names = re.search(r"enum Font : uint8_t \{ none, (.*) \};", BOARD)[1]
        sources = re.findall(
            r"^ *(?:id\((roboto_\d+)\)->get_lv_font\(\)"
            r"|&lv_font_(montserrat_\d+)),$",
            BOARD,
            re.MULTILINE,
        )
        fonts = {
            name: sizes.get(roboto) or int(montserrat.split("_")[1])
            for name, (roboto, montserrat) in zip(
                names.split(", "), sources, strict=True
            )
        }
        for name, size in fonts.items():
            self.assertEqual(name[1:], str(size))
        for orientation, row in self.rows():
            if row.name.startswith("lbl_"):
                self.assertIsNotNone(row.font, row.name)
            if row.font is None:
                continue
            with self.subTest(orientation=orientation, widget=row.name):
                self.assertIn(row.font, fonts)
                # A line of Roboto is a sixth taller than its size, and one of
                # Montserrat an eighth.
                share = 6 if row.font.startswith("r") else 8
                size = fonts[row.font]
                self.assertGreaterEqual(row.height, size + size // share)

    def test_turning_the_panel_leaves_nothing_behind(self) -> None:
        # The screen after a table has been applied may not depend on which
        # one was applied before it, so both have to set the same things.
        def apply(state: dict, orientation: str) -> dict:
            state = dict(state)
            for row in self.tables[orientation]:
                state[row.name, "box"] = row.box
                if row.font:
                    state[row.name, "font"] = row.font
            return state

        landscape = apply({}, "landscape")
        portrait = apply({}, "portrait")
        self.assertEqual(apply(portrait, "landscape"), landscape)
        self.assertEqual(apply(landscape, "portrait"), portrait)
        self.assertEqual(apply(landscape, "landscape"), landscape)

    def test_upcoming_tracks_show_under_the_playing_one(self) -> None:
        # The queue lists five tracks before the playing one, about as many as
        # fit, so what comes next shows only if the list is moved up far enough.
        portrait, landscape = re.search(
            r"id\(queue_rows_above\) = id\(layout_portrait\) \? (\d) : (\d);", BOARD
        ).groups()
        pad = int(
            re.search(r"!extend queue_row_pad\n *initial_value: '(\d+)'", BOARD)[1]
        )
        heights = {
            orientation: row.height
            for orientation, row in self.rows()
            if row.name == "queue_container"
        }
        first = self.defaults()
        queue = self.pages["page_queue"]["queue_container"]["yaml"]
        # The rows above, the height of the list, a line of the row's font, the
        # padding, and what LVGL's theme and a margin put between two rows.
        for screen, above, height, line, pad, gap in (
            (
                "480x480",
                first["queue_rows_above"],
                setting(queue, "height"),
                19,
                first["queue_row_pad"],
                12,
            ),
            ("landscape", int(landscape), heights["landscape"], 23, pad, 13),
            ("portrait", int(portrait), heights["portrait"], 23, pad, 13),
        ):
            with self.subTest(screen=screen):
                row = 2 * line + 4 + 2 * pad
                self.assertGreaterEqual(above, 1)
                self.assertGreaterEqual(height, (above + 1 + 2) * (row + gap))
        # The rows are not rebuilt when the panel is turned, so the layout has
        # to move the list itself, after it has set the rule.
        self.assertRegex(
            BOARD,
            r"(?s)id\(queue_rows_above\) = .*- script\.execute: ui_show_playing_track\n",
        )

    def defaults(self) -> dict[str, int]:
        """Return the first board's value of every global a board may write."""
        return {
            name: int(value)
            for name, value in re.findall(
                r"- id: (ring_\w+|queue_rows?_\w+)\n *type: \w+\n"
                r"(?: *restore_value: \w+\n)? *initial_value: '(-?\d+)'",
                INTERFACE,
            )
        }

    def test_the_first_board_keeps_its_numbers(self) -> None:
        # The ring and the size of a row are the 480x480 geometry that is still
        # in the YAML of the same widgets.
        ring = self.pages["page_player_minimal"]["progress_arc_m"]["yaml"]
        queue = self.pages["page_queue"]["queue_container"]["yaml"]
        self.assertEqual(
            self.defaults(),
            {
                "ring_radius": (setting(ring, "width") - setting(ring, "arc_width"))
                // 2,
                "ring_center_x": 0,
                "ring_center_y": setting(ring, "y"),
                "queue_row_width": setting(queue, "width") - 12,
                "queue_row_pad": 6,
                "queue_rows_above": 1,
            },
        )


if __name__ == "__main__":
    unittest.main()
