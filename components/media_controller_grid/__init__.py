"""The room-control grid of the paired ESP32-S3 firmware, and its editor.

This is an ESPHome external component rather than more YAML because two parts
of it cannot be written as lambdas: a POD written to NVS through
`make_preference`, and an `AsyncWebHandler` registered on `web_server_base`.
Everything it knows is in `media_controller_grid.h`; everything that reaches
Home Assistant is installed into it from `firmware/media-controller-paired.yaml`
and lives there.

**Only the paired firmware uses it.** The classic firmware resolves entity IDs
while compiling, in both directions, so it can never be handed a card at
runtime; that is a property of the variant, not a gap. See
`docs/ESP32_PAIRED_CONTROLLER.md`.

The editor is one HTML file, gzipped at codegen time and linked into flash, so
that a device serves it with nothing outside the house involved. The skin
previews beside it travel the same way and for the same reason, one small PNG
per configured skin and orientation.

The geometry is the board's: `columns`, `rows` and `cell` are the 480x480
panel's unless a board file says otherwise, and `portrait` gives a screen that
is not square its second grid. The columns times the cell have to be the width
of the screen in that orientation, and the rows times the cell its height.
Nothing here can check that, because the display belongs to the board file.
"""

import gzip
from pathlib import Path
import re

import esphome.codegen as cg
from esphome.components import font, web_server_base
from esphome.components.web_server_base import CONF_WEB_SERVER_BASE_ID
import esphome.config_validation as cv
from esphome.const import CONF_ID, CONF_PORT, CONF_SIZE, PLATFORM_ESP32
from esphome.core import CORE, ID, coroutine_with_priority
from esphome.coroutine import CoroPriority
from esphome.types import ConfigType

CODEOWNERS = ["@VahaC"]
DEPENDENCIES = ["network"]
AUTO_LOAD = ["json", "web_server_base"]

CONF_CELL = "cell"
CONF_COLUMNS = "columns"
CONF_FONTS = "fonts"
CONF_PORTRAIT = "portrait"
CONF_PREVIEWS = "previews"
CONF_RAW_DATA_ID = "raw_data_id"
CONF_ROWS = "rows"
CONF_SKINS = "skins"

# Where a skin's picture is looked for, named after the skin itself. These are
# the 480x480 panel's. A skin configured with no file here simply gets no
# preview: the editor then shows its name alone, which is still a usable
# choice.
#
# A board with other proportions names a directory in here instead, and that
# one has to be complete: it was asked for by name, so a missing file is a
# mistake rather than a choice.
PREVIEW_DIRECTORY = Path(__file__).parent / "previews"

ORIENTATIONS = ("landscape", "portrait")

# A cell and a span are four bits each in the stored layout, and a card fifteen
# cells wide is the widest that can be written down.
MAX_CELLS = 15

media_controller_grid_ns = cg.esphome_ns.namespace("media_controller_grid")
MediaControllerGrid = media_controller_grid_ns.class_(
    "MediaControllerGrid", cg.Component
)

GRID_SCHEMA = cv.Schema(
    {
        cv.Required(CONF_COLUMNS): cv.int_range(min=1, max=MAX_CELLS),
        cv.Required(CONF_ROWS): cv.int_range(min=1, max=MAX_CELLS),
    }
)


def _preview_names(config: ConfigType) -> list[str]:
    """Return what the pictures of this configuration's skins are called."""
    if CONF_PORTRAIT not in config:
        return list(config[CONF_SKINS])
    return [
        f"{skin}-{orientation}"
        for skin in config[CONF_SKINS]
        for orientation in ORIENTATIONS
    ]


def _validate_previews(config: ConfigType) -> ConfigType:
    """Refuse a preview set that is not there or not complete."""
    if (name := config.get(CONF_PREVIEWS)) is None:
        return config
    sets = {
        path.name for path in PREVIEW_DIRECTORY.iterdir() if path.is_dir()
    }
    if name not in sets:
        raise cv.Invalid(
            f"There is no directory '{name}' in {PREVIEW_DIRECTORY}",
            path=[CONF_PREVIEWS],
        )
    carried = _previews(config)
    if missing := [n for n in _preview_names(config) if n not in carried]:
        raise cv.Invalid(
            f"{PREVIEW_DIRECTORY / name} is missing "
            + ", ".join(f"{n}.png" for n in missing),
            path=[CONF_PREVIEWS],
        )
    return config


CONFIG_SCHEMA = cv.All(
    cv.Schema(
        {
            cv.GenerateID(): cv.declare_id(MediaControllerGrid),
            cv.GenerateID(CONF_WEB_SERVER_BASE_ID): cv.use_id(
                web_server_base.WebServerBase
            ),
            cv.Optional(CONF_PORT, default=80): cv.port,
            # The layouts the interface draws, in the spelling docs/CONTRACT.md
            # uses. They are configured rather than hard-coded in C++ because
            # which layouts exist is the interface's business: this component
            # only has to refuse a name that is not one of them before it is
            # passed on to Home Assistant.
            cv.Optional(CONF_SKINS, default=[]): cv.ensure_list(cv.string_strict),
            cv.Optional(CONF_COLUMNS, default=8): cv.int_range(
                min=1, max=MAX_CELLS
            ),
            cv.Optional(CONF_ROWS, default=8): cv.int_range(
                min=1, max=MAX_CELLS
            ),
            # In pixels, and the same in both orientations. No smaller than the
            # 40 px picture a one-cell card shows and the margin around it.
            cv.Optional(CONF_CELL, default=60): cv.int_range(min=48, max=240),
            # The grid of a panel hung the other way. Its presence is what
            # gives the panel a second arrangement; the first is then the one
            # for landscape.
            cv.Optional(CONF_PORTRAIT): GRID_SCHEMA,
            # The set of skin pictures drawn for this board.
            cv.Optional(CONF_PREVIEWS): cv.string_strict,
            # What a card is written in: its text, a large value, and a large
            # value on a wide card. Only their sizes are used, for the
            # editor's preview, and without them it is the first board's 16,
            # 30 and 36.
            cv.Optional(CONF_FONTS): cv.All(
                [cv.use_id(font.Font)], cv.Length(min=3, max=3)
            ),
            cv.GenerateID(CONF_RAW_DATA_ID): cv.declare_id(cg.uint8),
        }
    ).extend(cv.COMPONENT_SCHEMA),
    _validate_previews,
    cv.only_on([PLATFORM_ESP32]),
)


def _final_validate(config: ConfigType) -> ConfigType:
    """Account for the sockets a browser opens against the editor.

    The listening socket itself belongs to `web_server_base` and is registered
    there. These are the concurrent connections on top of it: a phone opening
    the page fetches the document and three JSON routes at once, then one skin
    preview per skin the device draws, in the orientation it is in, then one
    picture per row of the icon catalog Home Assistant publishes.

    Six, because that is what a browser will actually open at once against one
    origin, and the catalog is not known at codegen time in any case — it comes
    from Home Assistant at runtime, which is the whole point of it. A device
    that draws more skins than that reserves one per skin instead.
    """
    from esphome.components import socket

    socket.consume_sockets(
        max(6, len(config[CONF_SKINS])), "media_controller_grid"
    )(config)
    return config


FINAL_VALIDATE_SCHEMA = _final_validate


def _editor_bytes() -> bytes:
    """Return the editor page, gzipped.

    `mtime=0` so that an unchanged page produces an unchanged array and does
    not rewrite the build directory on every run.
    """
    source = Path(__file__).parent / "editor.html"
    return gzip.compress(source.read_bytes(), compresslevel=9, mtime=0)


def _identifier(skin: str) -> str:
    """Return a skin name reduced to something a C identifier may contain."""
    return re.sub(r"\W", "_", skin)


def _previews(config: ConfigType) -> dict[str, Path]:
    """Return the preview pictures for this board, keyed by name.

    The directory is listed and the name matched against what is in it,
    rather than a path being composed from the configured skin name: a skin
    name is free text from YAML, and building a filename out of one would let
    it point anywhere.
    """
    directory = PREVIEW_DIRECTORY
    if (name := config.get(CONF_PREVIEWS)) is not None:
        directory = directory / name
    if not directory.is_dir():
        return {}
    return {source.stem: source for source in directory.glob("*.png")}


def _preview_bytes(source: Path) -> bytes:
    """Return one preview picture.

    Deliberately **not** gzipped, unlike the editor beside it: a PNG is
    already deflate-compressed, and wrapping one in a gzip member makes it
    about twenty bytes larger while costing the device a decompression it
    does not need. The pictures are kept small where it actually pays —
    downsampled and quantised to a palette by tools/make-skin-previews.py.
    """
    return source.read_bytes()


def _font_sizes(config: ConfigType) -> list[int]:
    """Return the sizes of the configured fonts, as the board file left them."""
    sizes = {
        entry[CONF_ID].id: entry[CONF_SIZE]
        for entry in CORE.config.get("font", [])
    }
    return [sizes[reference.id] for reference in config[CONF_FONTS]]


@coroutine_with_priority(CoroPriority.WEB)
async def to_code(config: ConfigType) -> None:
    base = await cg.get_variable(config[CONF_WEB_SERVER_BASE_ID])

    var = cg.new_Pvariable(config[CONF_ID], base)
    await cg.register_component(var, config)
    cg.add(var.set_port(config[CONF_PORT]))
    cg.add(var.set_grid(config[CONF_COLUMNS], config[CONF_ROWS]))
    cg.add(var.set_cell(config[CONF_CELL]))
    max_cards = config[CONF_COLUMNS] * config[CONF_ROWS]
    if (portrait := config.get(CONF_PORTRAIT)) is not None:
        cg.add(
            var.set_portrait_grid(portrait[CONF_COLUMNS], portrait[CONF_ROWS])
        )
        max_cards = max(
            max_cards, portrait[CONF_COLUMNS] * portrait[CONF_ROWS]
        )
    # A define, because the blob a layout is stored in is sized on it. Another
    # value is another size, and a panel does not find what it had stored.
    cg.add_define("MEDIA_CONTROLLER_GRID_MAX_CARDS", max_cards)
    if CONF_FONTS in config:
        cg.add(var.set_text_sizes(*_font_sizes(config)))

    for skin in config[CONF_SKINS]:
        cg.add(var.add_skin(skin))
    # What each skin looks like, shown beside the list in the editor. A skin
    # with no picture is registered as a skin all the same: the editor falls
    # back to its name, which is still a usable choice.
    previews = _previews(config)
    for index, name in enumerate(_preview_names(config)):
        if name not in previews:
            continue
        preview = _preview_bytes(previews[name])
        # A skin name is the client's own vocabulary and need not be a C
        # identifier, so the array is numbered and the name only decorates
        # it. `set_preview` below is where the two are actually tied.
        preview_id = ID(
            f"media_controller_grid_preview_{index}_{_identifier(name)}",
            is_declaration=True,
            type=cg.uint8,
        )
        cg.add(
            var.set_preview(
                name,
                cg.progmem_array(preview_id, list(preview)),
                len(preview),
            )
        )

    page = _editor_bytes()
    array = cg.progmem_array(config[CONF_RAW_DATA_ID], list(page))
    cg.add(var.set_editor(array, len(page)))
