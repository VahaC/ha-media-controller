#!/usr/bin/env python3
"""Assemble the web installer from the compiled factory images.

The factory firmware is one binary per kind of board, flashed onto any number
of them by `installer/index.html` through ESP Web Tools. This script takes the
merged images ESPHome produced, checks that nothing personal ended up inside
them and that each belongs to the board it is about to be published for, and
lays the site out around them:

    installer/index.html                 the page (in the repository)
    installer/versions.json              which builds the page installs,
                                         and which builds a paired panel can
                                         install over the air
    installer/firmware/<version>/        the 480x480 board
        manifest.json
        media-controller-factory.factory.bin
        media-controller-paired.ota.bin
    installer/firmware/<version>/<slug>/ every other board, the same three

The boards are the `BOARDS` table below. **One run publishes all of them or
nothing**: a deploy replaces the whole site, so a board whose image was not
built would not stay at its previous version, it would disappear.

**The 480x480 board is written differently, and has to be.** Its files sit
directly under the version, and `versions.json` describes it at the top level
rather than under `boards`. Integrations already installed read the top-level
`builds` and offer what they find to every ESP32 panel they have, so a build
for any other board there would put the wrong image on a wall. See "The release
index" in docs/CONTRACT.md.

**Two binaries per board, and they are not interchangeable.** The factory
image is the merged one: bootloader, partition table and application, written
from offset zero over USB. The OTA image is the application alone, which is
the only thing an over-the-air update may write — it lands in the inactive
application slot and leaves the bootloader, the partition table and NVS exactly
where they are, which is why Wi-Fi credentials, the pairing token and the room
layout survive an update. Flashing the merged image over the air would
overwrite the partition table with itself from the wrong offset and brick
the device; publishing only the merged image, which is what this script used
to do, meant there was nothing an update could legally install at all.

`versions.json` therefore carries a digest of each OTA image and the contract
version the build speaks. Home Assistant downloads that file, checks the
SHA-256 before it offers anything to a panel, and refuses a build whose
contract it does not understand. See
`custom_components/media_controller/firmware_release.py`.

The version is in the path on purpose. A binary published at a fixed URL that
quietly changes under it is not something anybody can report a bug against:
"the installer" would mean a different firmware every week. Each build gets
its own directory, and `versions.json` says which one the page currently
offers.

The offsets are not guessed. `firmware.factory.bin` is the merged image
esptool itself produced from the bootloader, the partition table and the
application, so the manifest has exactly one part at offset 0 — see
"Manifest" in the ESP Web Tools documentation.

Usage:

    python tools/make-web-installer.py --build-dir <esphome build dir>

The build directory is the one ESPHome keeps every device's build under,
`firmware/.esphome/build` by default: each board is looked up in the
subdirectory named after its own `device_name`.

To try one board on a desk without compiling the others:

    python tools/make-web-installer.py --build-dir <esphome build dir> \
        --only <slug> --output <a directory outside installer/>

That writes a site with one board in it, which must never be published. So it
goes somewhere the workflows do not upload from, and it is refused outright in
continuous integration.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys

REPOSITORY = Path(__file__).resolve().parent.parent
INSTALLER = REPOSITORY / "installer"
FIRMWARE = REPOSITORY / "firmware"
PAIRED_YAML = FIRMWARE / "media-controller-paired.yaml"


@dataclass(frozen=True)
class Board:
    """One kind of hardware the site publishes an image for."""

    # What the firmware calls the board it was built for: the `board`
    # substitution, compiled into the image and compared with the update
    # manifest. The same string names the board in versions.json and on the
    # page.
    slug: str
    # The configuration that builds the shipped image.
    factory_yaml: Path
    # Its `device_name`, which ESPHome names the build subdirectory after.
    device_name: str
    # The merged image, as published.
    binary: str
    # The application on its own, for an over-the-air update. ESPHome writes
    # it beside the merged image as `firmware.ota.bin`; it is a plain copy of
    # the app partition image.
    ota_binary: str
    # What the install dialog calls it.
    manifest_name: str
    # Where the files go below installer/firmware/<version>/.
    directory: str


# The first one is the 480x480 board and the only one described at the top
# level of versions.json. Its names and paths are frozen; see the header.
BOARDS = (
    Board(
        slug="esp32-s3-4848s040",
        factory_yaml=FIRMWARE / "media-controller-factory.yaml",
        device_name="media-controller",
        binary="media-controller-factory.factory.bin",
        ota_binary="media-controller-paired.ota.bin",
        manifest_name="Media Controller panel",
        directory="",
    ),
    Board(
        slug="waveshare-s3-touch-lcd-4.3",
        factory_yaml=FIRMWARE / "media-controller-factory-waveshare-4.3.yaml",
        device_name="media-controller-43",
        binary="media-controller-factory-waveshare-4.3.factory.bin",
        ota_binary="media-controller-waveshare-4.3.ota.bin",
        manifest_name='Media Controller panel 4.3"',
        directory="waveshare-s3-touch-lcd-4.3",
    ),
)
TOP_LEVEL_BOARD = BOARDS[0]

# ESP Web Tools names the chip family exactly like this.
CHIP_FAMILY = "ESP32-S3"

# ---------------------------------------------------------------------------
# The partition table every panel in the field already has.
#
# This is checked rather than assumed, and it is checked here because getting
# it wrong cannot be fixed afterwards by any amount of code. An over-the-air
# update writes the inactive application slot and nothing else, so:
#
#   * there have to *be* two application slots. A build whose table had one
#     could never be updated over the air again, by anything;
#   * each has to be large enough for the image being published;
#   * and none of them may move. NVS holds the Wi-Fi credentials, the pairing
#     token, the room layout and the update bookkeeping. An update that
#     shifted its offset would leave every one of those unreadable on a
#     device that had no way back except a screwdriver and a cable.
#
# The values are read out of the image published as 0.5.0, which is what the
# earliest panels that can be updated this way are running. Every board has to
# match it: they are all 16 MB, and one table is one thing to keep still.
# ESPHome derives
# them from the flash size and the components in the configuration, so a
# change that added a custom partition, or moved to a different flash size,
# would silently produce a different table — and this is where that stops.
PARTITION_TABLE_OFFSET = 0x8000
PARTITION_TABLE_SIZE = 0x1000
PARTITION_ENTRY_SIZE = 32
PARTITION_ENTRY_MAGIC = 0x50AA
PARTITION_TYPE_APP = 0
PARTITION_TYPE_DATA = 1

# name, type, subtype, offset, size
EXPECTED_PARTITIONS = (
    ("otadata", PARTITION_TYPE_DATA, 0x00, 0x009000, 0x002000),
    ("phy_init", PARTITION_TYPE_DATA, 0x01, 0x00B000, 0x001000),
    ("app0", PARTITION_TYPE_APP, 0x10, 0x010000, 0x7C0000),
    ("app1", PARTITION_TYPE_APP, 0x11, 0x7D0000, 0x7C0000),
    ("nvs", PARTITION_TYPE_DATA, 0x02, 0xF90000, 0x070000),
)

# A universal image is only universal while none of these is in it. Every one
# is something that would make a copy of this binary personal to somebody:
#
# * an address would tie the image to one installation, which is the whole
#   thing this replaced;
# * the placeholder credentials the continuous-integration wrappers use would
#   mean a validation config had been compiled instead of this one;
# * a bearer token or an ESPHome key would be a credential shipped to
#   everybody who downloads the file.
#
# The check is a substring search over the whole image, which is crude and
# exactly right for the question being asked: none of these strings has any
# business being in a file that is published for anybody to download.
FORBIDDEN_STRINGS = (
    b"homeassistant.local",
    b"ci-validation",
    b"local-validation",
    b"!secret",
    b"wifi_ssid",
    b"media_controller_ha_token",
    b"media_controller_api_encryption_key",
    b"media_controller_ota_password",
)

# A Home Assistant long-lived token is a JWT and always starts like this.
TOKEN_PATTERN = re.compile(rb"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.")


def substitutions(text: str) -> dict[str, str]:
    """Return the top-level `substitutions:` block of one configuration."""
    block = re.search(
        r"^substitutions:[ \t]*\n((?:[ \t#].*\n|\n)*)", text + "\n", re.MULTILINE
    )
    if block is None:
        return {}
    return {
        match.group(1): match.group(2) or match.group(3) or ""
        for match in re.finditer(
            r'^  (\w+):[ \t]*(?:"([^"]*)"|([^\s#"]+))', block.group(1), re.MULTILINE
        )
    }


def _paired_substitution(name: str) -> str:
    """Return a substitution the paired firmware defines for every board."""
    value = substitutions(PAIRED_YAML.read_text(encoding="utf-8")).get(name)
    if not value:
        raise SystemExit(f"no {name} in {PAIRED_YAML}")
    return value


def firmware_version() -> str:
    """Return the version the factory images report.

    Read out of the paired firmware, which is where `firmware_version` is
    defined; every factory entrypoint inherits it, and `check_configuration`
    refuses one that does not. Reading the file rather than taking a
    command-line argument means the published binaries, their manifests and
    what a device tells Home Assistant can never disagree.
    """
    return _paired_substitution("firmware_version")


def contract_version() -> int:
    """Return the client-contract revision the factory images speak.

    Read out of the paired firmware beside `firmware_version`, for the same
    reason: the published index, the binary and what the device tells Home
    Assistant can then never disagree. Home Assistant refuses to offer a
    build whose contract it does not understand, so a wrong number here is a
    panel that is either never offered an update or offered one it cannot
    fully read.
    """
    return int(_paired_substitution("contract_version"))


def read_partition_table(image: bytes) -> list[tuple[str, int, int, int, int]]:
    """Return the partition table inside a merged image.

    The table is at a fixed offset in every ESP-IDF image and each entry is
    32 bytes beginning with a two-byte magic. Reading stops at the first
    entry that does not carry it, which is how the table ends.
    """
    table: list[tuple[str, int, int, int, int]] = []
    for start in range(
        PARTITION_TABLE_OFFSET,
        PARTITION_TABLE_OFFSET + PARTITION_TABLE_SIZE,
        PARTITION_ENTRY_SIZE,
    ):
        entry = image[start : start + PARTITION_ENTRY_SIZE]
        if len(entry) < PARTITION_ENTRY_SIZE:
            break
        (magic,) = struct.unpack("<H", entry[0:2])
        if magic != PARTITION_ENTRY_MAGIC:
            break
        kind, subtype = entry[2], entry[3]
        offset, size = struct.unpack("<II", entry[4:12])
        name = entry[12:28].split(b"\x00")[0].decode("ascii", "replace")
        table.append((name, kind, subtype, offset, size))
    return table


def check_partitions(image: bytes, ota_size: int) -> list[str]:
    """Return every reason this image would break over-the-air updates."""
    problems: list[str] = []
    table = read_partition_table(image)
    if not table:
        return ["no partition table was found in the merged image"]
    if table != list(EXPECTED_PARTITIONS):
        problems.append(
            "the partition table has changed, which would strand every "
            "panel already in the field: an update writes the application "
            "slot only, so a table that moves NVS destroys the Wi-Fi "
            "credentials, the pairing and the room layout of every device "
            "that installs it.\n"
            f"  published: {_describe(EXPECTED_PARTITIONS)}\n"
            f"  built:     {_describe(table)}"
        )
        return problems

    slot = next(size for name, _t, _s, _o, size in table if name == "app0")
    if ota_size > slot:
        problems.append(
            f"the application image is {ota_size:,} bytes and the "
            f"application slot is {slot:,}"
        )
    return problems


def _describe(table) -> str:
    """Return a partition table in one readable line."""
    return ", ".join(
        f"{name}@0x{offset:X}+0x{size:X}" for name, _t, _s, offset, size in table
    )


def find_image(build_dir: Path, board: Board, name: str) -> Path:
    """Return one of the two images ESPHome built for a board.

    Looked up in that board's own build subdirectory, so that another board's
    image, or somebody's personal build beside it, is never picked up instead.
    """
    directory = build_dir / board.device_name
    candidates = sorted(directory.glob(f"**/{name}"))
    if not candidates:
        raise SystemExit(
            f"error: {board.slug}: no {name} under {directory}; compile "
            f"firmware/{board.factory_yaml.name} first"
        )
    if len(candidates) > 1:
        raise SystemExit(
            f"error: {board.slug}: more than one {name} under "
            f"{directory}: {', '.join(str(c) for c in candidates)}"
        )
    return candidates[0]


def check_strays(build_dir: Path) -> list[str]:
    """Return every image in the build directory that belongs to no board.

    Nothing here would publish one. It is refused because it means the
    directory is not the one a release was built in, or that a board was
    compiled and is missing from the table above.
    """
    expected = {board.device_name for board in BOARDS}
    return [
        f"{image} is not an image of any board this site publishes"
        for image in sorted(build_dir.glob("**/firmware.factory.bin"))
        if image.relative_to(build_dir).parts[0] not in expected
    ]


def check_board(image: bytes, board: Board, what: str) -> list[str]:
    """Return every reason this image is not the one for this board.

    Every board reports the same chip and the same version number, so nothing
    downstream can tell two images apart: the browser flashes what it is given,
    and a panel that installed the other board's build over the air would join
    the network, confirm the build and leave a black screen. The firmware
    compiles its own slug in, which is what makes it possible to ask here.
    """
    problems: list[str] = []
    if board.slug.encode() not in image:
        problems.append(
            f"the {what} does not contain the board name {board.slug!r}, so it "
            "was not built for this board"
        )
    for other in BOARDS:
        if other != board and other.slug.encode() in image:
            problems.append(
                f"the {what} contains {other.slug!r}, which is another board"
            )
    return problems


def check_image(image: bytes) -> list[str]:
    """Return every reason this image must not be published."""
    problems: list[str] = []
    for needle in FORBIDDEN_STRINGS:
        if needle in image:
            problems.append(
                f"the image contains {needle.decode()!r}, which makes it "
                "personal to one installation"
            )
    if TOKEN_PATTERN.search(image):
        problems.append("the image appears to contain a Home Assistant token")
    return problems


def configuration_files(
    board: Board,
) -> tuple[list[tuple[str, str]], dict[str, str], list[str]]:
    """Return every file a factory entrypoint is made of, as (name, text).

    An entrypoint may be a few lines around an `!include` of another one, so
    reading it alone would say nothing about what is built. The second value
    is the substitutions as ESPHome sees them, where the including file wins;
    the third is everything that could not be read.
    """
    files: list[tuple[str, str]] = []
    values: dict[str, str] = {}
    problems: list[str] = []
    seen: set[Path] = set()

    def read(path: Path) -> None:
        if path in seen:
            return
        seen.add(path)
        if not path.is_file():
            problems.append(f"{path.name} does not exist")
            return
        text = path.read_text(encoding="utf-8")
        files.append((path.name, text))
        for name, value in substitutions(text).items():
            values.setdefault(name, value)
        for match in re.finditer(
            r"^[^#\n]*?!include[ \t]+(?:\{[ \t]*file:[ \t]*)?"
            r"[\"']?((?:\$\{\w+\}|[^\s\"',}])+)",
            text,
            re.MULTILINE,
        ):
            target = re.sub(
                r"\$\{(\w+)\}",
                lambda name: values.get(name.group(1), name.group(0)),
                match.group(1),
            )
            if "${" in target:
                problems.append(f"{path.name} includes {target}, which is not set")
            else:
                read(path.parent / target)

    read(board.factory_yaml)
    return files, values, problems


def check_configuration(board: Board) -> list[str]:
    """Return every reason a factory entrypoint is not shippable.

    A source-level check beside the binary one: a credential can be absent
    from the compiled image and still be in the file somebody reads to
    understand what was built.
    """
    files, values, problems = configuration_files(board)
    entrypoint = board.factory_yaml.name

    if values.get("ha_url") != "":
        problems.append(f"{entrypoint} must set ha_url to an empty string")
    if values.get("board") != board.slug:
        problems.append(
            f"{entrypoint} builds for board {values.get('board')!r}, not "
            f"{board.slug!r}"
        )
    # The index publishes the paired firmware's numbers for every board. An
    # entrypoint with one of its own would report something else, and Home
    # Assistant would offer the same update to that panel for ever.
    for name in ("firmware_version", "contract_version"):
        if values and values.get(name) != _paired_substitution(name):
            problems.append(f"{entrypoint} must inherit {name}, not set it")

    for name, text in files:
        problems += _check_file(name, text)
    return problems


def _check_file(name: str, text: str) -> list[str]:
    """Return every reason one file may not be part of a shipped image."""
    problems: list[str] = []
    # A station network makes the image somebody's own network's. The access
    # point's own `ssid:` is two levels down, under `ap:`, and is the name of
    # the recovery network rather than a credential — so the check is written
    # against indentation rather than against the word.
    if re.search(r"^  ssid:", text, re.MULTILINE):
        problems.append(f"{name} must join no Wi-Fi network of its own")
    if re.search(r"^\s*networks:", text, re.MULTILINE):
        problems.append(f"{name} must carry no Wi-Fi networks")
    if re.search(r"^\s*password:", text, re.MULTILINE):
        problems.append(f"{name} must carry no password")
    if re.search(r"^\s*key:", text, re.MULTILINE):
        problems.append(
            f"{name} must carry no API encryption key: a key shared by every "
            "copy of one image is not a key"
        )
    # Contract version 9. `api:` is what defines USE_API, USE_API is what
    # publishes the `_esphomelib._tcp` mDNS record, and that record is what
    # makes a panel appear in the ESPHome integration. A shipped image that
    # had one back would work perfectly and quietly undo the whole version.
    if re.search(r"^api:", text, re.MULTILINE):
        problems.append(
            f"{name} must not declare the ESPHome native API: a panel flashed "
            "from this image must not appear in the ESPHome integration"
        )
    if re.search(r"^\s*-\s*platform:\s*esphome\s*$", text, re.MULTILINE):
        problems.append(
            f"{name} must not enable ESPHome OTA: its password would be the "
            "same on every device flashed from this image"
        )
    return problems


def write_board(
    site: Path, version: str, board: Board, image: bytes, ota_image: bytes
) -> dict:
    """Write one board's manifest and binaries; return its index entry."""
    relative = "/".join(filter(None, ("firmware", version, board.directory)))
    target = site / relative
    target.mkdir(parents=True, exist_ok=True)

    (target / board.binary).write_bytes(image)
    (target / board.ota_binary).write_bytes(ota_image)

    manifest = {
        "name": board.manifest_name,
        "version": version,
        "home_assistant_domain": "media_controller",
        # The panel keeps its Wi-Fi and its pairing across an install, so
        # erasing is offered rather than forced: an update should not send a
        # working panel back to a pairing screen.
        "new_install_prompt_erase": True,
        # Long enough for an ESP32-S3 to bring up the display and the rest of
        # the firmware before the installer offers the Wi-Fi step.
        "new_install_improv_wait_time": 15,
        "builds": [
            {
                "chipFamily": CHIP_FAMILY,
                # One part at offset 0: this is the merged image esptool
                # produced, not the application on its own, so there are no
                # offsets to work out here.
                "parts": [{"path": board.binary, "offset": 0}],
            }
        ],
    }
    _write_json(target / "manifest.json", manifest)

    # One build, because a deploy replaces the whole site: an index that
    # listed last month's version would name a binary that is no longer
    # there. What is added here is everything an update needs to be decided
    # without downloading anything first — which revision of the client
    # contract this build speaks, how large the application image is, and
    # what it hashes to.
    #
    # `release_url` is deliberately absent rather than guessed. Releases here
    # are written by hand and their tags do not always match the firmware
    # version, and a link that 404s is worse than the documentation link Home
    # Assistant falls back to. Add one to this file by hand when a release
    # has notes worth reading.
    return {
        "latest": version,
        "builds": [
            {
                "version": version,
                "contract_version": contract_version(),
                "manifest": f"{relative}/manifest.json",
                "ota": {
                    "path": f"{relative}/{board.ota_binary}",
                    "size": len(ota_image),
                    "sha256": hashlib.sha256(ota_image).hexdigest(),
                    "md5": hashlib.md5(
                        ota_image, usedforsecurity=False
                    ).hexdigest(),
                },
            }
        ],
    }


def write_site(
    site: Path, version: str, images: list[tuple[Board, bytes, bytes]]
) -> None:
    """Write every board's files, and then the index that names them."""
    site.mkdir(parents=True, exist_ok=True)
    if site != INSTALLER:
        shutil.copyfile(INSTALLER / "index.html", site / "index.html")

    entries = {
        board.slug: write_board(site, version, board, image, ota_image)
        for board, image, ota_image in images
    }
    # An empty list is what a site without the 480x480 board has here. Only
    # --only can produce one, and the page shows that board as not available.
    top_level = entries.pop(TOP_LEVEL_BOARD.slug, {"builds": []})
    _write_json(site / "versions.json", {**top_level, "boards": entries})


def _write_json(path: Path, payload: dict) -> None:
    path.write_bytes(
        (json.dumps(payload, indent=2) + "\n").encode("utf-8")
    )


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Assemble the web installer from the compiled factory images."
    )
    parser.add_argument(
        "--build-dir",
        required=True,
        type=Path,
        help="the directory ESPHome keeps every device's build under",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=INSTALLER,
        help="write the site here instead of into installer/",
    )
    parser.add_argument(
        "--only",
        metavar="SLUG",
        choices=[board.slug for board in BOARDS],
        help="a local test of one board; needs --output, refused in CI",
    )
    arguments = parser.parse_args(argv)
    arguments.output = arguments.output.resolve()

    # A site with one board in it would take the others off the page, and off
    # the update entity of every panel that has one.
    if arguments.only:
        if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
            parser.error("--only is for a local test and never for a release")
        if arguments.output.is_relative_to(INSTALLER):
            parser.error(
                "--only needs --output with a directory outside installer/, "
                "which is what gets published"
            )
    return arguments


def main(argv: list[str] | None = None) -> int:
    arguments = _arguments(argv)
    boards = [
        board for board in BOARDS if arguments.only in (None, board.slug)
    ]

    # Everything is read and checked before anything is written, so a refusal
    # never leaves half a site behind.
    problems = check_strays(arguments.build_dir)
    images: list[tuple[Board, bytes, bytes]] = []
    for board in boards:
        image = find_image(
            arguments.build_dir, board, "firmware.factory.bin"
        ).read_bytes()
        ota_image = find_image(
            arguments.build_dir, board, "firmware.ota.bin"
        ).read_bytes()
        images.append((board, image, ota_image))
        problems += [
            f"{board.slug}: {problem}"
            for problem in (
                check_configuration(board)
                + check_image(image)
                + check_partitions(image, len(ota_image))
                + check_board(image, board, "factory image")
                + check_board(ota_image, board, "over-the-air image")
            )
        ]
    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 1

    version = firmware_version()
    write_site(arguments.output, version, images)
    for board, image, ota_image in images:
        print(
            f"{board.slug} {version}: {len(image):,} bytes over USB, "
            f"{len(ota_image):,} over the air -> {arguments.output}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
