#!/usr/bin/env python3
"""Check that the published installer site is internally complete.

ESP Web Tools fails at flash time when a manifest names a file that is not
there, and the failure a person sees is a download error in a dialog rather
than anything that says which file. The whole site is small enough to check
outright, so it is checked here instead: every manifest the index offers for
every board, every part every manifest names, the shape of both documents, and
that the page and the index agree on which boards there are.

Run after tools/make-web-installer.py, and before anything is deployed:

    python tools/check-installer-manifest.py [--site <directory>]

A site assembled with --only fails here, on purpose: it is not one to deploy.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

REPOSITORY = Path(__file__).resolve().parent.parent
INSTALLER = REPOSITORY / "installer"

# The board versions.json describes at its top level rather than under
# `boards`. See "The release index" in docs/CONTRACT.md.
TOP_LEVEL_BOARD = "esp32-s3-4848s040"

# The chip families ESP Web Tools understands. A typo here is otherwise a
# device that is offered and then refused with "not supported".
CHIP_FAMILIES = {
    "ESP32",
    "ESP32-C2",
    "ESP32-C3",
    "ESP32-C5",
    "ESP32-C6",
    "ESP32-H2",
    "ESP32-P4",
    "ESP32-S2",
    "ESP32-S3",
    "ESP8266",
}


def _load(path: Path, where: str, problems: list[str]) -> dict | None:
    """Return a JSON document, recording why it could not be read."""
    if not path.is_file():
        problems.append(f"{where} is missing")
        return None
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        problems.append(f"{where} is not JSON: {error}")
        return None
    if not isinstance(document, dict):
        problems.append(f"{where} is not a JSON object")
        return None
    return document


def check_manifest(site: Path, where: str, problems: list[str]) -> None:
    """Check one ESP Web Tools manifest and the binaries it names."""
    path = site / where
    document = _load(path, where, problems)
    if document is None:
        return

    for field in ("name", "version", "builds"):
        if not document.get(field):
            problems.append(f"{where} has no {field}")

    builds = document.get("builds")
    if not isinstance(builds, list) or not builds:
        problems.append(f"{where} lists no builds")
        return

    for index, build in enumerate(builds):
        family = build.get("chipFamily")
        if family not in CHIP_FAMILIES:
            problems.append(f"{where} build {index} names chip {family!r}")
        parts = build.get("parts")
        if not isinstance(parts, list) or not parts:
            problems.append(f"{where} build {index} names no parts")
            continue
        for part in parts:
            name = part.get("path")
            if not name:
                problems.append(f"{where} build {index} has a part with no path")
                continue
            if not isinstance(part.get("offset"), int):
                problems.append(f"{where} names {name} with no integer offset")
            if str(name).startswith(("http://", "https://")):
                # An absolute URL is allowed by the format and deliberately
                # not used here: the site has to be self-contained, so that a
                # release cannot be broken by something outside it.
                problems.append(f"{where} names {name} outside the site")
                continue
            binary = path.parent / str(name)
            if not binary.is_file():
                problems.append(f"{where} names {name}, which was not built")
            elif binary.stat().st_size == 0:
                problems.append(f"{where} names {name}, which is empty")


def check_ota(site: Path, where: str, build: dict, problems: list[str]) -> None:
    """Check the over-the-air half of one entry in the version index.

    This is the half Home Assistant reads, and it fails differently from a
    missing flash binary: nothing goes wrong at release time, and a panel on
    a wall is simply never offered an update, or is offered one whose digest
    will not match. Both are found here instead.
    """
    where = f"{where} build {build.get('version')!r}"

    contract = build.get("contract_version")
    if not isinstance(contract, int) or isinstance(contract, bool) or contract < 1:
        problems.append(f"{where} names no usable contract_version")

    ota = build.get("ota")
    if not isinstance(ota, dict):
        problems.append(
            f"{where} carries no ota block, so no panel can be updated to it"
        )
        return

    path = ota.get("path")
    if not path or str(path).startswith(("http://", "https://")):
        problems.append(f"{where} names no over-the-air image inside the site")
        return

    binary = site / str(path)
    if not binary.is_file():
        problems.append(f"{where} names {path}, which was not built")
        return

    payload = binary.read_bytes()
    if ota.get("size") != len(payload):
        problems.append(
            f"{where} says {ota.get('size')} bytes and {path} is {len(payload)}"
        )
    for algorithm in ("sha256", "md5"):
        expected = ota.get(algorithm)
        actual = hashlib.new(
            algorithm, payload, usedforsecurity=False
        ).hexdigest()
        if expected != actual:
            problems.append(
                f"{where} names a {algorithm} of {expected!r} and {path} "
                f"hashes to {actual!r}"
            )


def check_board(
    site: Path, where: str, section: object, problems: list[str]
) -> list[str]:
    """Check what the index offers for one board; return the files it names."""
    if not isinstance(section, dict):
        problems.append(f"{where} is not a JSON object")
        return []
    builds = section.get("builds")
    if not isinstance(builds, list) or not builds:
        problems.append(f"{where} offers no build")
        return []

    named: list[str] = []
    versions = set()
    for build in builds:
        if not isinstance(build, dict) or not build.get("manifest"):
            problems.append(f"{where} has a build with no manifest")
            continue
        versions.add(build.get("version"))
        check_manifest(site, str(build["manifest"]), problems)
        check_ota(site, where, build, problems)
        named.append(str(build["manifest"]))
        if isinstance(build.get("ota"), dict) and build["ota"].get("path"):
            named.append(str(build["ota"]["path"]))
    if section.get("latest") not in versions:
        problems.append(f"{where} names a latest version it does not offer")
    return named


def check_site(site: Path) -> list[str]:
    """Return every reason this site must not be deployed."""
    problems: list[str] = []

    offered: set[str] = set()
    page = site / "index.html"
    if page.is_file():
        offered = set(
            re.findall(
                r'<input\b[^>]*\bname="board"[^>]*\bvalue="([^"]+)"',
                page.read_text(encoding="utf-8"),
            )
        )
    else:
        problems.append("index.html is missing")

    index = _load(site / "versions.json", "versions.json", problems)
    if index is None:
        return problems

    others = index.get("boards", {})
    if not isinstance(others, dict):
        problems.append("versions.json has a boards key that is not an object")
        others = {}

    owner: dict[str, str] = {}
    for board, section in {TOP_LEVEL_BOARD: index, **others}.items():
        where = "versions.json"
        if section is not index:
            where += f" board {board!r}"
        for name in check_board(site, where, section, problems):
            # One board handed another's image is a black screen on a wall.
            if name in owner:
                problems.append(f"{where} names {name}, which is {owner[name]}'s")
            owner.setdefault(name, board)

    if TOP_LEVEL_BOARD in others:
        problems.append(
            f"versions.json lists {TOP_LEVEL_BOARD!r} under boards; it belongs "
            "at the top level, where installed integrations read it"
        )
    # A choice with nothing behind it reads "not available yet" to everybody
    # who owns that board, and an image the page never offers cannot be
    # installed at all.
    published = {TOP_LEVEL_BOARD, *others}
    for board in sorted(offered - published):
        problems.append(f"index.html offers {board!r}, which versions.json has not")
    for board in sorted(published - offered):
        problems.append(f"versions.json has {board!r}, which index.html never offers")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check that the installer site is internally complete."
    )
    parser.add_argument(
        "--site",
        type=Path,
        default=INSTALLER,
        help="the site to check, installer/ unless given",
    )
    problems = check_site(parser.parse_args(argv).site)

    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    if problems:
        return 1
    print("the installer site is complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
