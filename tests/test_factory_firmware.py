"""Static checks that the factory images stay universal.

One binary per kind of board is flashed onto every panel from a public web
page, so the rule each has to keep is unusually blunt: nothing personal to one
installation may be in it. That is a property of a few files rather than of any
function, and none of those files is Python, so it is checked here — before a
build, rather than by reading a 5 MB image afterwards.

`tools/make-web-installer.py` checks the compiled image for the same things
and refuses to publish one that fails. This is the earlier half: it catches a
change to the configuration in the pull request that made it, and it says
which line is wrong. The script itself is run here too, against images made up
for the purpose, because the one thing worse than a build it refuses is a
release that quietly lost a board.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
from types import ModuleType
import unittest
from unittest import mock

REPO = Path(__file__).parents[1]
FIRMWARE = REPO / "firmware"
# The 480x480 entrypoint, which every other one is built on.
FACTORY = FIRMWARE / "media-controller-factory.yaml"
PAIRED = FIRMWARE / "media-controller-paired.yaml"
EXAMPLE = FIRMWARE / "media-controller-paired.example.yaml"
UI = FIRMWARE / "media-controller-ui.yaml"
INSTALLER = REPO / "installer"
REQUIREMENTS = FIRMWARE / "requirements.txt"
WORKFLOWS = REPO / ".github" / "workflows"
CONTRACT = REPO / "docs" / "CONTRACT.md"

# The image the first updatable panels are running. It is build output and is
# not committed, so anything that reads it skips when it is not there — a
# checkout has no copy, and a maintainer who has just run the packaging
# script does.
RELEASED_IMAGE = (
    INSTALLER / "firmware" / "0.5.0" / "media-controller-factory.factory.bin"
)


def _load_tool(name: str) -> ModuleType:
    """Import a script from tools/, whose name is not an identifier."""
    spec = importlib.util.spec_from_file_location(
        f"media_controller_{name.replace('-', '_')}",
        REPO / "tools" / f"{name}.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


make_web_installer = _load_tool("make-web-installer")
check_installer_manifest = _load_tool("check-installer-manifest")

BOARDS = make_web_installer.BOARDS
SQUARE, WAVESHARE = BOARDS
BOARD_FILES = [FIRMWARE / "boards" / f"{board.slug}.yaml" for board in BOARDS]
# Everything a panel from the web installer runs.
SHIPPED = [
    PAIRED,
    UI,
    *BOARD_FILES,
    *(board.factory_yaml for board in BOARDS),
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class FactoryEntrypointTests(unittest.TestCase):
    """Verify that the shipped images carry nothing installation-specific."""

    def test_every_entrypoint_and_board_file_exists(self) -> None:
        for path in SHIPPED:
            with self.subTest(path=path.name):
                self.assertTrue(path.is_file())

    def test_the_shipped_configurations_are_impersonal(self) -> None:
        # The same rule the publishing script enforces, so a change that
        # breaks it fails here rather than at the end of a fifteen-minute
        # compile.
        for board in BOARDS:
            with self.subTest(board=board.slug):
                self.assertEqual(make_web_installer.check_configuration(board), [])

    def test_the_publishing_table_matches_the_entrypoints(self) -> None:
        # The script finds an image in the subdirectory ESPHome names after
        # device_name, so a rename on one side is a board that "was not
        # built". Two boards sharing one would overwrite each other's build.
        for board in BOARDS:
            with self.subTest(board=board.slug):
                _files, values, problems = (
                    make_web_installer.configuration_files(board)
                )
                self.assertEqual(problems, [])
                self.assertEqual(values["device_name"], board.device_name)
                self.assertEqual(values["board"], board.slug)
        for field in ("slug", "device_name", "directory"):
            self.assertEqual(
                len({getattr(board, field) for board in BOARDS}), len(BOARDS)
            )

    def test_the_second_board_is_the_first_entrypoint_and_a_few_lines(
        self,
    ) -> None:
        # Everything that makes an image shippable is in the first one. A copy
        # would be a second place to forget Improv, or the empty address.
        text = _read(WAVESHARE.factory_yaml)
        self.assertIn("!include media-controller-factory.yaml", text)
        self.assertIn("name: media_controller.esp32s3_factory_43", text)
        self.assertNotIn("media-controller-ui.yaml", text)

    def test_a_configuration_is_read_through_its_includes(self) -> None:
        for board, board_file in zip(BOARDS, BOARD_FILES):
            with self.subTest(board=board.slug):
                files, _values, _problems = (
                    make_web_installer.configuration_files(board)
                )
                names = [name for name, _text in files]
                for path in (FACTORY, PAIRED, UI, board_file):
                    self.assertIn(path.name, names)

    def test_no_address_is_compiled_in(self) -> None:
        self.assertTrue(
            re.search(r'^\s*ha_url:\s*""\s*$', _read(FACTORY), re.MULTILINE)
        )

    def test_the_interface_is_not_duplicated(self) -> None:
        # The factory image is the paired firmware plus four things. A second
        # copy of the LVGL interface would be two interfaces to keep in step.
        text = _read(FACTORY)
        self.assertIn("!include media-controller-paired.yaml", text)
        self.assertNotIn("media-controller-ui.yaml", text)

    def test_wi_fi_arrives_at_runtime(self) -> None:
        text = _read(FACTORY)
        self.assertIn("improv_serial:", text)
        self.assertIn("captive_portal:", text)

    def test_every_device_gets_its_own_name(self) -> None:
        self.assertIn("name_add_mac_suffix: true", _read(FACTORY))

    def test_no_shipped_firmware_declares_the_native_api(self) -> None:
        # Contract version 9, and the whole of it rather than a tidy-up.
        #
        # `api:` is what defines USE_API; USE_API is what makes ESPHome's mDNS
        # component publish `_esphomelib._tcp`; and that record is the only
        # thing the ESPHome integration's zeroconf discovery looks for. No
        # key, no record, and a panel that cannot appear in an integration it
        # is supposed to have left.
        #
        # The failure mode this catches is quiet: a key put back by accident
        # compiles, boots and works, and the only symptom is a panel turning
        # up in ESPHome again. An owner of a package build may still add one
        # in their own device YAML; these files are what every panel from the
        # web installer runs.
        for config in SHIPPED:
            with self.subTest(config=config.name):
                self.assertIsNone(
                    re.search(r"^api:", _read(config), re.MULTILINE)
                )

    def test_the_interface_publishes_no_entity_of_its_own(self) -> None:
        # The twelve theme values and the seven diagnostics used to be named
        # ESPHome entities, which is to say entities of the *ESPHome* device
        # rather than of the panel. They travel over the contract now, and a
        # `name:` that came back would put a second copy of one of them in
        # Home Assistant for anybody who opted the native API back in.
        for path in (UI, *BOARD_FILES):
            with self.subTest(path=path.name):
                self.assertIsNone(
                    re.search(r"^\s+name:\s", _read(path), re.MULTILINE)
                )

    def test_the_display_reports_what_it_measured(self) -> None:
        # The panel has no ESPHome device page and no log anybody can reach,
        # so a counter it keeps and never sends is a counter nobody reads.
        # These three are the only evidence that a change to the panel timing
        # below helped, and the status report is the only channel out.
        report = _read(PAIRED)
        for key in ("display_fps", "display_desyncs", "display_flushes",
                    "display_jitter_us"):
            with self.subTest(key=key):
                self.assertIn(f'\\"{key}\\"', report)
                self.assertIn(f"`{key}`", _read(CONTRACT))

    def test_the_panel_does_not_restart_its_transfer_every_frame(self) -> None:
        # Upstream's RGB drivers ask ESP-IDF, once per main-loop
        # iteration, to restart the DMA channel at the next VSYNC. ESP-IDF
        # honours that inside the VSYNC interrupt and says in the source what
        # it costs: an interrupt that arrives after the back porch has run out
        # re-sends bytes the controller already latched, which is a frame
        # drawn from the wrong offset. On this panel that was the jumping.
        #
        # The forks exist to make it optional and every board turns it off.
        # A `true` here would be the whole diagnosis quietly undone: it still
        # compiles, still boots, and the only symptom is the picture twitching
        # again on every repaint.
        for path in BOARD_FILES:
            with self.subTest(path=path.name):
                self.assertIsNotNone(
                    re.search(r"^\s+force_restart:\s+false\s*$", _read(path),
                              re.MULTILINE)
                )

    def test_the_bounce_buffer_divides_the_display_height(self) -> None:
        # esp_lcd_new_rgb_panel() requires the frame buffer to be a whole
        # number of bounce buffers and refuses the panel otherwise, and a
        # refused panel on a wall is a black screen with no log behind it.
        # The components validate this too; this catches it in the file. Both
        # displays scan 480 lines however the picture on them is turned.
        for path in BOARD_FILES:
            with self.subTest(path=path.name):
                lines = re.search(r"^\s+bounce_buffer_lines:\s+(\d+)",
                                  _read(path), re.MULTILINE)
                assert lines is not None, "no bounce_buffer_lines"
                self.assertEqual(480 % int(lines.group(1)), 0)

    def test_the_toolchain_is_pinned(self) -> None:
        # Not a tidiness rule. ESPHome decides from its own defaults whether
        # the bootloader it builds can roll an update back, and an
        # application update cannot replace a bootloader afterwards. An
        # unpinned toolchain leaves that to whichever release happened to be
        # newest on the day, for a device that goes on a wall.
        self.assertTrue(
            re.search(r"^esphome==\d+\.\d+", _read(REQUIREMENTS), re.MULTILINE)
        )
        for workflow in ("firmware.yml", "installer.yml"):
            with self.subTest(workflow=workflow):
                text = _read(WORKFLOWS / workflow)
                self.assertIn("pip install -r firmware/requirements.txt", text)
                self.assertNotIn("pip install esphome", text)


class OverTheAirTests(unittest.TestCase):
    """Verify that an update is authorised per device and can be undone."""

    def test_the_shipped_image_carries_no_esphome_ota(self) -> None:
        # The platform with a password and a listening socket. A password
        # compiled into a public binary is the same password on every panel
        # flashed from it.
        for path in SHIPPED:
            with self.subTest(path=path.name):
                self.assertIsNone(
                    re.search(
                        r"^\s*-\s*platform:\s*esphome\s*$",
                        _read(path),
                        re.MULTILINE,
                    )
                )

    def test_an_image_for_another_board_is_refused(self) -> None:
        # Two boards share one version number, and the wrong image confirms
        # itself: it reaches Home Assistant and shows nothing. This comparison
        # is also what puts the slug into the binary, which is how
        # make-web-installer.py knows whose image it is holding.
        text = _read(PAIRED)
        self.assertRegex(
            text,
            r'board\.empty\(\) \? !unnamed_is_ours\s+: board != "\$\{board\}"',
        )
        self.assertRegex(
            text, re.compile(rf"^  board: \"?{SQUARE.slug}\"?$", re.MULTILINE)
        )

    def test_an_image_for_no_named_board_is_the_480_one(self) -> None:
        # An integration that names no board knows only that one. Which panel
        # this is has to be settled while the configuration is read: a
        # comparison in the lambda would put the name of the 480x480 board
        # into every other image, and check_board refuses such an image.
        self.assertIn(
            "const bool unnamed_is_ours =\n"
            + " " * 30
            + f"${{'true' if board == '{SQUARE.slug}' else 'false'}};",
            _read(PAIRED),
        )

    def test_no_shared_source_names_a_board(self) -> None:
        # The other half of the same rule: what every image is built from
        # names one only where the name does not reach the image.
        sources = [PAIRED, UI, FACTORY, *REPO.glob("components/**/*.cpp")]
        sources += REPO.glob("components/**/*.h")
        allowed = re.compile(
            rf"^  board: \"?{SQUARE.slug}\"?$|\$\{{'true' if board == "
        )
        for path in sources:
            for number, line in enumerate(_read(path).splitlines(), 1):
                code = line.lstrip()
                if code.startswith(("#", "//", "*", "/*")):
                    continue
                if allowed.search(line):
                    continue
                with self.subTest(path=path.name, line=number):
                    for board in BOARDS:
                        self.assertNotIn(board.slug, line)

    def test_a_panel_says_which_board_it_is(self) -> None:
        # Home Assistant offers a 4.3 inch panel nothing until it does.
        text = _read(PAIRED)
        report = text[text.index("- id: report_status") :]
        report = report[: report.index("return json;")]
        self.assertIn('"\\"board\\":\\"${board}\\","', report)

    def test_the_update_client_is_the_one_that_opens_no_port(self) -> None:
        text = _read(PAIRED)
        self.assertIn("- platform: http_request", text)
        self.assertIn("id: panel_ota", text)
        self.assertIn("ota.http_request.flash:", text)

    def test_the_captive_portal_route_is_not_widened(self) -> None:
        # Adding an outbound update client must not touch the one inbound
        # route this image has, which stays narrowed to the recovery access
        # point by this define.
        self.assertIn('-DUSE_WEBSERVER_OTA_DISABLED', _read(FACTORY))

    def test_rollback_is_not_left_to_the_defaults(self) -> None:
        # Both values differ from ESPHome's, and both have to: an orderly
        # restart is not evidence that an image works, and the timer must not
        # confirm an image that verify_new_image is about to roll back.
        block = re.search(
            r"^safe_mode:\n(?:^ .*\n)+", _read(PAIRED), re.MULTILINE
        )
        assert block is not None, "safe_mode is not declared"
        self.assertIn("boot_is_good_on_shutdown: false", block.group(0))
        self.assertIn("boot_is_good_after: 15min", block.group(0))

    def test_an_image_is_confirmed_by_reaching_home_assistant(self) -> None:
        # Not by starting. A build that boots and can never reach Home
        # Assistant again is the failure this whole mechanism exists to undo.
        text = _read(PAIRED)
        self.assertIn("safe_mode.mark_successful:", text)
        self.assertIn("id(config_seen)", text)
        self.assertIn("id(confirm_boot)->execute();", text)

    def test_a_new_image_that_goes_quiet_restarts_itself(self) -> None:
        # The bootloader rolls back on a reset before confirmation, so an
        # image that never resets is never rolled back. This is the reset.
        text = _read(PAIRED)
        self.assertIn("id(update_proving)", text)
        self.assertIn("App.safe_reboot();", text)

    def test_the_target_version_survives_the_update(self) -> None:
        # The only thing the next boot can use to tell an update that worked
        # from one the bootloader undid, so it has to be in flash.
        declaration = re.search(
            r"^  - id: update_target_version\n(?:^ .*\n)+",
            _read(PAIRED),
            re.MULTILINE,
        )
        assert declaration is not None, "update_target_version is not declared"
        self.assertIn("restore_value: true", declaration.group(0))

    def test_a_build_configured_at_compile_time_refuses_the_command(
        self,
    ) -> None:
        # What Home Assistant offers is the published factory image, which
        # carries no Wi-Fi, no address and no credentials at all. A panel
        # flashed from it keeps all of those across an update because they
        # are in NVS; a build from the example configuration compiled them
        # in and would lose them, coming back on its recovery access point
        # with no way to reach either Home Assistant or ESPHome. Home
        # Assistant cannot tell the two apart, so the firmware does, from
        # the one value the factory image deliberately leaves empty.
        text = _read(PAIRED)
        latch = re.search(
            r'block = id\(json_object\)\(payload, "update"\);'
            r".*?id\(want_update_version\) = version;",
            text,
            re.DOTALL,
        )
        assert latch is not None, "the update command is no longer latched"
        self.assertIn('std::string("${ha_url}").size() > 0', latch.group(0))

    def test_the_example_configuration_is_what_that_refuses(self) -> None:
        # The guard above means nothing unless the package route really does
        # compile an address in. It is also what makes that route a build of
        # its owner's rather than a copy of the published one.
        address = re.search(
            r'^  ha_url:\s*"([^"]*)"', _read(EXAMPLE), re.MULTILINE
        )
        assert address is not None, "the example names no ha_url"
        self.assertNotEqual("", address.group(1))
        # And that the factory image still leaves it empty, which is what
        # test_no_address_is_compiled_in guards for its own reasons and this
        # guard now also depends on.
        self.assertTrue(
            re.search(r'^\s*ha_url:\s*""\s*$', _read(FACTORY), re.MULTILINE)
        )

    def test_the_download_address_is_built_from_the_paired_address(self) -> None:
        # A path from Home Assistant joined to the address this device is
        # already using, and refused unless it is on this route. Nothing
        # arrives from anywhere else.
        text = _read(PAIRED)
        self.assertIn(
            'path.rfind(\n                                         '
            '"/api/media_controller/panel_firmware/",',
            text,
        )
        self.assertIn("id(update_url) = id(ha_base) + path;", text)


class PartitionTableTests(unittest.TestCase):
    """Verify the one thing no later code change could repair.

    An update writes the inactive application slot and nothing else. So there
    have to be two of them, they have to be large enough, and none of the
    partitions may move — NVS holds the Wi-Fi credentials, the pairing token
    and the room layout of every panel already installed.
    """

    def test_two_application_slots_are_expected(self) -> None:
        names = [name for name, *_rest in make_web_installer.EXPECTED_PARTITIONS]
        self.assertIn("app0", names)
        self.assertIn("app1", names)
        self.assertIn("otadata", names)
        self.assertIn("nvs", names)

    def test_the_expected_table_matches_the_released_image(self) -> None:
        if not RELEASED_IMAGE.is_file():
            self.skipTest("the released image is build output and is absent")
        table = make_web_installer.read_partition_table(
            RELEASED_IMAGE.read_bytes()
        )
        self.assertEqual(
            table, list(make_web_installer.EXPECTED_PARTITIONS)
        )

    def test_a_moved_table_is_refused(self) -> None:
        if not RELEASED_IMAGE.is_file():
            self.skipTest("the released image is build output and is absent")
        image = bytearray(RELEASED_IMAGE.read_bytes())
        # Move nvs by one flash sector, which is exactly the change that
        # would destroy every installed panel's pairing.
        entry = make_web_installer.PARTITION_TABLE_OFFSET + 4 * 32
        image[entry + 4] = (image[entry + 4] + 0x10) & 0xFF
        problems = make_web_installer.check_partitions(bytes(image), 2_000_000)
        self.assertEqual(len(problems), 1)
        self.assertIn("partition table has changed", problems[0])

    def test_an_image_too_large_for_a_slot_is_refused(self) -> None:
        if not RELEASED_IMAGE.is_file():
            self.skipTest("the released image is build output and is absent")
        problems = make_web_installer.check_partitions(
            RELEASED_IMAGE.read_bytes(), 9_000_000
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("application slot", problems[0])

    def test_the_contract_version_is_read_from_the_firmware(self) -> None:
        self.assertGreaterEqual(make_web_installer.contract_version(), 8)


class PairedFirmwareTests(unittest.TestCase):
    def test_an_unchanged_document_still_says_what_is_playing(self) -> None:
        # The player payload writes the same flag, so an identical config
        # document can still have it to correct: read behind the digest, it
        # would keep the display on, or off, until something else changed.
        text = _read(PAIRED)
        script = text[text.index("- id: apply_config_payload") :]
        flag = script.index("id(player_playing) = playing")
        self.assertLess(flag, script.index("id(payload_digest_moved)("))
        self.assertEqual(script.count("id(player_playing) ="), 1)

    """Verify that the paired firmware learns its address instead of holding it."""

    def test_the_address_is_a_runtime_global(self) -> None:
        # Declared, and restored: a device that boots while Home Assistant is
        # down has to know where to ask once it comes back.
        declaration = re.search(
            r"^  - id: ha_base\n(?:^ .*\n)+", _read(PAIRED), re.MULTILINE
        )
        assert declaration is not None, "ha_base is not declared"
        self.assertIn("restore_value: true", declaration.group(0))

    def test_nothing_builds_a_url_out_of_the_substitution(self) -> None:
        # ${ha_url} survives only in the boot lambda that copies a
        # compile-time address into the global, which is what keeps existing
        # package-based installations behaving as they always did. Every other
        # use would be an address that a factory image cannot have.
        bootstrap_lines = {
            'if (std::string("${ha_url}").size() > 0) {',
            'id(ha_base) = "${ha_url}";',
        }
        offenders = [
            line
            for line in _read(PAIRED).splitlines()
            if "${ha_url}" in line
            and line.strip() not in bootstrap_lines
            and not line.strip().startswith("#")
            and not line.strip().startswith("ha_url:")
        ]
        self.assertEqual(offenders, [])

    def test_the_provisioning_endpoint_is_declared(self) -> None:
        text = _read(PAIRED)
        self.assertIn("media_controller_provision:", text)
        # Each external component on its own line since the push endpoint
        # joined the two that were there, so this asserts membership rather
        # than one spelling of the list.
        for component in (
            "media_controller_grid",
            "media_controller_provision",
            "media_controller_push",
        ):
            self.assertIn(f"      - {component}", text)
        self.assertIn("set_apply_handler", text)

    def test_the_push_endpoint_is_declared_and_wired(self) -> None:
        # The other direction: the two payloads the panel used to poll for are
        # posted to it. Both handlers have to be installed, because a route
        # with no handler behind it answers 503 and the panel would fall back
        # to polling forever without saying why.
        text = _read(PAIRED)
        self.assertIn("media_controller_push:", text)
        self.assertIn("set_player_handler", text)
        self.assertIn("set_config_handler", text)

    def test_a_push_reaches_the_same_parser_as_a_poll(self) -> None:
        # The point of extracting the two parsers: a field honoured when it
        # was polled must be honoured when it is pushed. Each script is
        # referenced twice -- once by the poll's on_response and once by the
        # handler the push component calls -- plus its own definition.
        text = _read(PAIRED)
        for script in ("apply_player_payload", "apply_config_payload"):
            self.assertEqual(text.count(script), 3, script)

    def test_the_push_key_is_minted_and_reported(self) -> None:
        # Without a key the routes refuse everything, and without the report
        # Home Assistant never learns the key. Both halves or neither.
        text = _read(PAIRED)
        self.assertIn("id(panel_push)->set_key(", text)
        self.assertIn('json += ",\\"push_key\\":\\"" + id(push_key)', text)

    def test_the_endpoint_is_told_every_time_the_state_changes(self) -> None:
        # It answers only while the device is unpaired, and it learns which it
        # is from here. A path that stores a token without saying so would
        # leave the endpoint open on a paired device — so all three are
        # asserted rather than the fact that the call exists somewhere.
        text = _read(PAIRED)
        self.assertEqual(text.count("set_state("), 3)
        # Pairing by being polled, pairing by being pushed to, and the one
        # place that reopens it: show_start_page, which forget_token calls.
        self.assertIn(
            "id(panel_provision)->set_state(!id(ha_token).empty(),", text
        )
        self.assertEqual(
            text.count("id(panel_provision)->set_state(true, std::string());"),
            2,
        )

    def test_the_discovery_record_names_the_port_it_serves(self) -> None:
        # Home Assistant decides the direction of pairing from this: port 0
        # means "waits to be polled", which is what the T560 tablet is.
        text = _read(PAIRED)
        match = re.search(
            r"- service: _media-controller\n\s+protocol: _tcp\n\s+port: (\d+)",
            text,
        )
        assert match is not None, "the mDNS service record was not found"
        self.assertEqual(match.group(1), "80")

    def test_polling_stops_when_no_address_is_known(self) -> None:
        # A factory device has no address to poll, and a request-per-three-
        # seconds against nothing would be a log line per three seconds.
        self.assertIn("if (id(ha_base).empty()) {", _read(PAIRED))


class InterfacePackageTests(unittest.TestCase):
    """Verify that the shared interface names no address at all."""

    def test_only_the_expected_substitutions_are_used(self) -> None:
        # Where the images are, and which board file to read.
        used = set(re.findall(r"\$\{(\w+)\}", _read(UI)))
        self.assertEqual(used, {"asset_base_url", "board"})

    def test_a_board_file_stays_behind_the_same_seam(self) -> None:
        # Pins and geometry. It may also say where its display driver is
        # fetched from, and nothing about Home Assistant.
        allowed = {"asset_base_url", "board", "grid_component_source"}
        for path in BOARD_FILES:
            with self.subTest(path=path.name):
                text = _read(path)
                self.assertLessEqual(
                    set(re.findall(r"\$\{(\w+)\}", text)), allowed
                )
                self.assertNotIn("homeassistant.", text)
                self.assertIn("id: ui_apply_layout", text)

    def test_the_album_art_placeholder_is_unroutable(self) -> None:
        # online_image needs a URL at compile time and the real one is written
        # at runtime. 0.0.0.0 fails loudly rather than reaching a stranger.
        self.assertEqual(_read(UI).count('url: "http://0.0.0.0/"'), 2)


class InstallerSiteTests(unittest.TestCase):
    """Verify the page that flashes the image."""

    def test_the_page_exists(self) -> None:
        self.assertTrue((INSTALLER / "index.html").is_file())

    def test_the_page_reads_a_versioned_manifest(self) -> None:
        text = _read(INSTALLER / "index.html")
        self.assertIn("versions.json", text)
        self.assertIn("esp-web-install-button", text)

    def test_the_flasher_is_pinned_to_one_that_restarts_the_board(self) -> None:
        # A range picks up a new flasher without a commit here. 10.5.0 to
        # 10.5.2 restart a board they have written into download mode, and
        # the dialog then ends without its Wi-Fi step.
        versions = re.findall(
            r"esp-web-tools@([^/\"]+)/", _read(INSTALLER / "index.html")
        )
        self.assertEqual(len(versions), 1)
        self.assertRegex(versions[0], r"^\d+\.\d+\.\d+$")
        self.assertNotIn(versions[0], {"10.5.0", "10.5.1", "10.5.2"})

    def test_the_page_resets_the_board_behind_a_ch343(self) -> None:
        # Without it the Waveshare board needs BOOT held to be flashed, is not
        # restarted afterwards and is never offered the Wi-Fi step.
        text = _read(INSTALLER / "index.html")
        start = text.index('<script id="ch343-reset">')
        script = text[start:text.index("</script>", start)]
        # It has to be in place before the flasher opens a port, and must not
        # touch the other board, whose bridge resets in the usual way.
        self.assertLess(start, text.index("esp-web-tools@10"))
        self.assertIn("0x1a86", script)
        self.assertIn("0x55d3", script)
        self.assertIn("SerialPort.prototype.open", script)
        self.assertIn("SerialPort.prototype.setSignals", script)

    def test_the_page_checks_the_browser(self) -> None:
        text = _read(INSTALLER / "index.html")
        self.assertIn('"serial" in navigator', text)
        self.assertIn("isSecureContext", text)

    def test_the_page_offers_every_board_and_preselects_none(self) -> None:
        # The browser sees the same chip on both, so the wrong choice is a
        # black screen and a default would be the wrong choice for half of
        # the people who trusted it.
        text = _read(INSTALLER / "index.html")
        radios = [
            tag for tag in re.findall(r"<input\b[^>]*>", text)
            if 'name="board"' in tag
        ]
        self.assertEqual(
            [re.search(r'value="([^"]+)"', tag).group(1) for tag in radios],
            [board.slug for board in BOARDS],
        )
        for tag in radios:
            self.assertNotIn("checked", tag)
            # Browsers put a form back the way it was on a reload.
            self.assertIn('autocomplete="off"', tag)

        button = re.search(r"<button\b[^>]*slot=\"activate\"[^>]*>", text)
        assert button is not None, "the install button was not found"
        self.assertRegex(button.group(0), r"\bdisabled\b")
        self.assertNotRegex(text, r"<esp-web-install-button[^>]*\bmanifest=")

    def test_the_page_says_what_it_needs_to(self) -> None:
        text = _read(INSTALLER / "index.html")
        for phrase in (
            "ESP32-S3-4848S040",
            "ESP32-S3-Touch-LCD-4.3",
            "ESP32-S3-LCD-4.3",
            "UART",
            "N16R8",
            "BOOT",
            "RESET",
            "Chrome",
            "Edge",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_no_build_output_is_committed(self) -> None:
        # The binary, its manifest and the version index are produced by the
        # workflow; a copy in the repository would go stale the first time the
        # firmware changed. Checked against .gitignore rather than the working
        # tree, because a maintainer who has just run the packaging script has
        # them on disk and is not doing anything wrong.
        ignored = _read(REPO / ".gitignore")
        self.assertIn("installer/firmware/", ignored)
        self.assertIn("installer/versions.json", ignored)

    def test_a_dev_tag_does_not_publish_the_page(self) -> None:
        # GitHub applies the patterns in order, so the exclusion has to follow
        # the pattern it narrows.
        self.assertRegex(
            _read(WORKFLOWS / "installer.yml"),
            r'tags:\n\s+- "v\*"\n\s+- "!v\*-dev"\n',
        )


def _fake_image(board, *, table=None, extra: bytes = b"") -> bytes:
    """Return just enough of a merged image for the script to accept it."""
    image = bytearray(0x10000)
    start = make_web_installer.PARTITION_TABLE_OFFSET
    for index, (name, kind, subtype, offset, size) in enumerate(
        table or make_web_installer.EXPECTED_PARTITIONS
    ):
        entry = struct.pack(
            "<HBBII16sI",
            make_web_installer.PARTITION_ENTRY_MAGIC,
            kind,
            subtype,
            offset,
            size,
            name.encode(),
            0,
        )
        image[start + index * 32 : start + (index + 1) * 32] = entry
    return bytes(image) + b"app " + board.slug.encode() + b"\0" + extra


class AssemblyTests(unittest.TestCase):
    """Run the publishing scripts against images made up for the purpose."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.build = Path(directory.name).resolve() / "build"
        self.site = Path(directory.name).resolve() / "site"
        for board in BOARDS:
            self.put(board, _fake_image(board))
        # The configurations have their own tests above; these are about what
        # happens to the images. CI is what these tests may be running in, and
        # is something the script asks about.
        for patch in (
            mock.patch.object(
                make_web_installer, "check_configuration", return_value=[]
            ),
            mock.patch.dict(os.environ),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("CI", "GITHUB_ACTIONS"):
            os.environ.pop(name, None)

    def put(self, board, image: bytes, ota: bytes | None = None) -> None:
        directory = self.build / board.device_name / "build"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "firmware.factory.bin").write_bytes(image)
        (directory / "firmware.ota.bin").write_bytes(
            image[0x10000:] if ota is None else ota
        )

    def make(self, *arguments: str) -> tuple[int, str]:
        """Run the script; return its exit code and what it complained of."""
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    code = make_web_installer.main(
                        ["--build-dir", str(self.build), *arguments]
                    )
                except SystemExit as exit_:
                    if isinstance(exit_.code, str):
                        errors.write(exit_.code)
                    code = 1
        return code, errors.getvalue()

    def refused(self, *expected: str) -> None:
        code, errors = self.make("--output", str(self.site))
        self.assertEqual(code, 1)
        for phrase in expected:
            self.assertIn(phrase, errors)
        # Nothing half-written: the site is one step from being deployed.
        self.assertFalse(self.site.exists())

    def index(self) -> dict:
        return json.loads(_read(self.site / "versions.json"))

    def test_every_board_is_published(self) -> None:
        self.assertEqual(self.make("--output", str(self.site)), (0, ""))
        self.assertEqual(check_installer_manifest.check_site(self.site), [])

        version = make_web_installer.firmware_version()
        index = self.index()
        self.assertEqual(list(index), ["latest", "builds", "boards"])
        self.assertEqual(list(index["boards"]), [WAVESHARE.slug])
        self.assertEqual(index["latest"], version)
        self.assertEqual(index["boards"][WAVESHARE.slug]["latest"], version)
        # Spelled out rather than derived: installed integrations and links to
        # released binaries depend on the first group staying exactly here.
        for section, manifest, ota in (
            (
                index,
                f"firmware/{version}/manifest.json",
                f"firmware/{version}/media-controller-paired.ota.bin",
            ),
            (
                index["boards"][WAVESHARE.slug],
                f"firmware/{version}/waveshare-s3-touch-lcd-4.3/manifest.json",
                f"firmware/{version}/waveshare-s3-touch-lcd-4.3/"
                "media-controller-waveshare-4.3.ota.bin",
            ),
        ):
            (build,) = section["builds"]
            self.assertEqual(
                list(build), ["version", "contract_version", "manifest", "ota"]
            )
            self.assertEqual(build["manifest"], manifest)
            self.assertEqual(build["ota"]["path"], ota)

        root = self.site / "firmware" / version
        for path, board in (
            (root / "media-controller-factory.factory.bin", SQUARE),
            (
                root / "waveshare-s3-touch-lcd-4.3"
                / "media-controller-factory-waveshare-4.3.factory.bin",
                WAVESHARE,
            ),
        ):
            self.assertEqual(path.read_bytes(), _fake_image(board))
            manifest = json.loads(_read(path.parent / "manifest.json"))
            self.assertEqual(
                manifest["builds"][0]["parts"],
                [{"path": path.name, "offset": 0}],
            )

    def test_a_board_that_was_not_built_stops_the_release(self) -> None:
        for name in ("firmware.factory.bin", "firmware.ota.bin"):
            with self.subTest(name=name):
                self.put(WAVESHARE, _fake_image(WAVESHARE))
                (
                    self.build / WAVESHARE.device_name / "build" / name
                ).unlink()
                self.refused(WAVESHARE.slug, f"no {name}")

    def test_two_images_for_one_board_are_refused(self) -> None:
        other = self.build / SQUARE.device_name / ".pioenvs"
        other.mkdir()
        (other / "firmware.factory.bin").write_bytes(_fake_image(SQUARE))
        self.refused(SQUARE.slug, "more than one firmware.factory.bin")

    def test_an_image_of_no_known_board_is_refused(self) -> None:
        stray = self.build / "somebodys-own-panel" / "build"
        stray.mkdir(parents=True)
        (stray / "firmware.factory.bin").write_bytes(_fake_image(SQUARE))
        self.refused("somebodys-own-panel", "not an image of any board")

    def test_an_image_built_for_the_other_board_is_refused(self) -> None:
        self.put(WAVESHARE, _fake_image(SQUARE))
        self.refused(
            f"does not contain the board name '{WAVESHARE.slug}'",
            f"contains '{SQUARE.slug}', which is another board",
        )

    def test_the_over_the_air_image_is_asked_too(self) -> None:
        # It is the one a panel installs with nobody looking.
        self.put(
            WAVESHARE,
            _fake_image(WAVESHARE),
            ota=_fake_image(SQUARE)[0x10000:],
        )
        self.refused("the over-the-air image does not contain")

    def test_every_check_runs_for_every_board(self) -> None:
        moved = list(make_web_installer.EXPECTED_PARTITIONS)
        moved[-1] = ("nvs", 1, 0x02, 0xF80000, 0x070000)
        for board in BOARDS:
            for image, complaint in (
                (
                    _fake_image(board, extra=b"http://homeassistant.local:8123"),
                    "personal to one installation",
                ),
                (_fake_image(board, table=moved), "partition table has changed"),
            ):
                with self.subTest(board=board.slug, complaint=complaint):
                    self.put(board, image)
                    self.refused(f"{board.slug}: ", complaint)
                    self.put(board, _fake_image(board))

    def test_one_board_can_be_tried_locally(self) -> None:
        for board in BOARDS:
            with self.subTest(board=board.slug):
                other = next(b for b in BOARDS if b != board)
                code, errors = self.make(
                    "--only", board.slug, "--output", str(self.site)
                )
                self.assertEqual((code, errors), (0, ""))
                self.assertTrue((self.site / "index.html").is_file())
                # And what it wrote can not be mistaken for a release.
                problems = "\n".join(
                    check_installer_manifest.check_site(self.site)
                )
                self.assertIn(
                    "offers no build" if other == SQUARE else other.slug, problems
                )

    def test_one_board_is_never_a_release(self) -> None:
        only = ("--only", WAVESHARE.slug)
        for arguments in (
            only,
            (*only, "--output", str(INSTALLER)),
            (*only, "--output", str(INSTALLER / "test")),
        ):
            with self.subTest(arguments=arguments):
                code, errors = self.make(*arguments)
                self.assertEqual(code, 1)
                self.assertIn("outside installer/", errors)

        os.environ["CI"] = "true"
        code, errors = self.make(*only, "--output", str(self.site))
        self.assertEqual(code, 1)
        self.assertIn("never for a release", errors)
        self.assertFalse(self.site.exists())
        for workflow in WORKFLOWS.glob("*.yml"):
            self.assertNotIn("--only", _read(workflow))

    def test_the_site_check_covers_every_board(self) -> None:
        version = make_web_installer.firmware_version()
        folders = {
            SQUARE.slug: self.site / "firmware" / version,
            WAVESHARE.slug: self.site / "firmware" / version / WAVESHARE.slug,
        }
        for board in BOARDS:
            for name, complaint in (
                (board.binary, "which was not built"),
                (board.ota_binary, "which was not built"),
                ("manifest.json", "is missing"),
            ):
                with self.subTest(board=board.slug, name=name):
                    self.make("--output", str(self.site))
                    (folders[board.slug] / name).unlink()
                    problems = check_installer_manifest.check_site(self.site)
                    self.assertEqual(len(problems), 1, problems)
                    self.assertIn(complaint, problems[0])

            with self.subTest(board=board.slug, name="digest"):
                self.make("--output", str(self.site))
                (folders[board.slug] / board.ota_binary).write_bytes(b"other")
                problems = check_installer_manifest.check_site(self.site)
                self.assertEqual(len(problems), 3, problems)

    def _problems_after(self, change) -> str:
        """Edit a good index and return what the site check says of it."""
        self.make("--output", str(self.site))
        index = self.index()
        change(index)
        (self.site / "versions.json").write_text(
            json.dumps(index), encoding="utf-8", newline="\n"
        )
        return "\n".join(check_installer_manifest.check_site(self.site))

    def test_the_site_check_notices_a_lost_or_confused_board(self) -> None:
        def lose(index: dict) -> None:
            del index["boards"]

        def confuse(index: dict) -> None:
            index["boards"][WAVESHARE.slug]["builds"] = index["builds"]

        def misplace(index: dict) -> None:
            index["boards"][SQUARE.slug] = index["boards"].pop(WAVESHARE.slug)

        def outdate(index: dict) -> None:
            index["boards"][WAVESHARE.slug]["latest"] = "0.0.1"

        for change, complaint in (
            (lose, f"index.html offers '{WAVESHARE.slug}'"),
            (confuse, f"which is {SQUARE.slug}'s"),
            (misplace, "belongs at the top level"),
            (outdate, "a latest version it does not offer"),
        ):
            with self.subTest(change=change.__name__):
                self.assertIn(complaint, self._problems_after(change))


class ConfigurationCheckTests(unittest.TestCase):
    """Verify that a credential cannot hide behind an include."""

    BASE = (
        'substitutions:\n  device_name: mine\n  board: {slug}\n'
        '  ha_url: ""\n'
        "packages:\n  paired: !include {paired}\n"
    )

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name).resolve()
        self.base = self.directory / "base.yaml"
        self.write(
            "base.yaml",
            self.BASE.format(slug=SQUARE.slug, paired="paired.yaml"),
        )
        # The two numbers are read from the real file whatever the entrypoint
        # under test includes, so the stand-in has to agree with it.
        self.write(
            "paired.yaml",
            "substitutions:\n"
            '  ha_url: "http://homeassistant.local:8123"\n'
            f'  firmware_version: "{make_web_installer.firmware_version()}"\n'
            f'  contract_version: "{make_web_installer.contract_version()}"\n'
            "# reached by a relative !include from nowhere\n"
            "packages:\n  board: !include boards/${board}.yaml\n",
        )
        for board in BOARDS:
            self.write(f"boards/{board.slug}.yaml", "spi:\n")

    def write(self, name: str, text: str) -> None:
        path = self.directory / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def check(self, entry: str) -> list[str]:
        self.write("entry.yaml", entry)
        board = make_web_installer.Board(
            slug=WAVESHARE.slug,
            factory_yaml=self.directory / "entry.yaml",
            device_name="",
            binary="",
            ota_binary="",
            manifest_name="",
            directory="",
        )
        return make_web_installer.check_configuration(board)

    ENTRY = (
        f"substitutions:\n  board: {WAVESHARE.slug}  # this one\n"
        "packages:\n  factory: !include base.yaml\n"
    )

    def test_an_entrypoint_that_only_includes_is_enough(self) -> None:
        self.assertEqual(self.check(self.ENTRY), [])

    def test_the_wrong_board_is_noticed(self) -> None:
        (problem,) = self.check("packages:\n  factory: !include base.yaml\n")
        self.assertIn(f"builds for board '{SQUARE.slug}'", problem)

    def test_an_address_in_the_outer_file_wins(self) -> None:
        (problem,) = self.check(
            self.ENTRY.replace("packages:", '  ha_url: "http://10.0.0.2"\npackages:')
        )
        self.assertIn("ha_url", problem)

    def test_a_version_of_its_own_is_refused(self) -> None:
        (problem,) = self.check(
            self.ENTRY.replace("packages:", '  firmware_version: "9.9"\npackages:')
        )
        self.assertIn("must inherit firmware_version", problem)

    def test_a_missing_include_is_refused(self) -> None:
        (self.directory / "boards" / f"{WAVESHARE.slug}.yaml").unlink()
        self.assertEqual(
            self.check(self.ENTRY), [f"{WAVESHARE.slug}.yaml does not exist"]
        )

    def test_what_an_included_file_carries_is_found(self) -> None:
        for snippet, complaint in (
            ("api:\n", "native API"),
            ("wifi:\n  ssid: home\n", "Wi-Fi network of its own"),
            ("wifi:\n  networks:\n", "no Wi-Fi networks"),
            ("ota:\n  - platform: esphome\n", "ESPHome OTA"),
            ("ota:\n  - platform: web\n    password: x\n", "no password"),
        ):
            with self.subTest(snippet=snippet):
                self.write(f"boards/{WAVESHARE.slug}.yaml", snippet)
                (problem,) = self.check(self.ENTRY)
                self.assertIn(complaint, problem)
                self.assertIn(f"{WAVESHARE.slug}.yaml", problem)


class ImageScanTests(unittest.TestCase):
    """Verify the scan that stands between a build and a published binary."""

    def test_a_clean_image_passes(self) -> None:
        self.assertEqual(make_web_installer.check_image(b"\x00" * 4096), [])

    def test_an_address_is_caught(self) -> None:
        problems = make_web_installer.check_image(
            b"junk http://homeassistant.local:8123 junk"
        )
        self.assertEqual(len(problems), 1)

    def test_a_token_is_caught(self) -> None:
        problems = make_web_installer.check_image(
            b"\x00eyJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJhYmMifQ.c2ln\x00"
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("token", problems[0])

    def test_a_validation_wrapper_is_caught(self) -> None:
        # If this ever fires, a continuous-integration wrapper was compiled
        # and published instead of the factory entrypoint.
        self.assertNotEqual(
            make_web_installer.check_image(b"ci-validation-password"), []
        )

    def test_the_version_is_read_from_the_firmware(self) -> None:
        self.assertRegex(make_web_installer.firmware_version(), r"^\d+\.\d+")


if __name__ == "__main__":
    unittest.main()
