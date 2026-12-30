"""Tests for the panel settings, commands, and status report rules."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

MODULE_PATH = (
    Path(__file__).parents[1]
    / "custom_components"
    / "media_controller"
    / "panel_state.py"
)
SPEC = importlib.util.spec_from_file_location(
    "media_controller_panel_state", MODULE_PATH
)
assert SPEC is not None and SPEC.loader is not None
panel_state = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = panel_state
SPEC.loader.exec_module(panel_state)


class SettingsTests(unittest.TestCase):
    """Verify that a stored settings record is always usable."""

    def test_defaults_when_nothing_is_stored(self) -> None:
        settings = panel_state.PanelSettings.from_stored(None)
        self.assertEqual(settings.poll_interval_ms, 1000)
        self.assertEqual(settings.playlist_poll_interval_ms, 60000)
        self.assertEqual(settings.screen_off_seconds, 30)

    def test_out_of_range_values_are_clamped(self) -> None:
        settings = panel_state.PanelSettings.from_stored(
            {
                "poll_interval_ms": 1,
                "playlist_poll_interval_ms": 99999999,
                "screen_off_seconds": 2,
            }
        )
        self.assertEqual(settings.poll_interval_ms, 500)
        self.assertEqual(settings.playlist_poll_interval_ms, 3600000)
        self.assertEqual(settings.screen_off_seconds, 5)

    def test_no_skin_is_chosen_by_default(self) -> None:
        settings = panel_state.PanelSettings.from_stored(None)
        self.assertEqual(settings.player_skin, "")

    def test_no_rotation_is_chosen_by_default(self) -> None:
        settings = panel_state.PanelSettings.from_stored(None)
        self.assertIsNone(settings.screen_rotation)
        self.assertNotIn("screen_rotation", settings.as_payload())

    def test_supported_rotations_survive_a_round_trip(self) -> None:
        for angle in (0, 90, 180, 270):
            with self.subTest(angle=angle):
                settings = panel_state.PanelSettings.from_stored(
                    {"screen_rotation": angle}
                )
                self.assertEqual(settings.screen_rotation, angle)
                self.assertEqual(settings.as_payload()["screen_rotation"], angle)

    def test_invalid_rotations_are_dropped(self) -> None:
        for angle in (None, True, "180", -90, 45, 360):
            with self.subTest(angle=angle):
                settings = panel_state.PanelSettings.from_stored(
                    {"screen_rotation": angle}
                )
                self.assertIsNone(settings.screen_rotation)
                self.assertNotIn("screen_rotation", settings.as_payload())

    def test_nobody_has_chosen_screen_off_while_playing_by_default(
        self,
    ) -> None:
        settings = panel_state.PanelSettings.from_stored(None)
        self.assertIsNone(settings.screen_off_while_playing)
        self.assertNotIn("screen_off_while_playing", settings.as_payload())

    def test_either_choice_survives_a_round_trip(self) -> None:
        # False is a choice too, and must not be dropped with the absent one.
        for chosen in (True, False):
            with self.subTest(chosen=chosen):
                settings = panel_state.PanelSettings().with_value(
                    "screen_off_while_playing", chosen
                )
                self.assertIs(
                    settings.as_payload()["screen_off_while_playing"], chosen
                )
                self.assertEqual(
                    panel_state.PanelSettings.from_stored(settings.as_stored()),
                    settings,
                )

    def test_anything_but_a_boolean_is_no_choice(self) -> None:
        for value in (None, 0, 1, "on", "false", []):
            with self.subTest(value=value):
                settings = panel_state.PanelSettings.from_stored(
                    {"screen_off_while_playing": value}
                )
                self.assertNotIn(
                    "screen_off_while_playing", settings.as_payload()
                )

    def test_an_unchosen_skin_is_left_out_of_the_payload(self) -> None:
        """A client that was never configured keeps its own fallback."""
        settings = panel_state.PanelSettings.from_stored(None)
        self.assertNotIn("player_skin", settings.as_payload())
        self.assertIn("player_skin", settings.as_stored())

    def test_a_chosen_skin_is_sent(self) -> None:
        for skin in ("cassette", "cover_card"):
            with self.subTest(skin=skin):
                settings = panel_state.PanelSettings.from_stored(
                    {"player_skin": skin}
                )
                self.assertEqual(settings.player_skin, skin)
                self.assertEqual(settings.as_payload()["player_skin"], skin)

    def test_a_value_that_could_not_be_a_layout_name_is_dropped(self) -> None:
        """The vocabulary is the client profile's; only the shape is checked."""
        for value in ("", "   ", None, 7, True, "x" * 33, "drop table;",
                      "with space"):
            with self.subTest(value=value):
                settings = panel_state.PanelSettings.from_stored(
                    {"player_skin": value}
                )
                self.assertEqual(settings.player_skin, "")

    def test_a_skin_name_is_normalised(self) -> None:
        settings = panel_state.PanelSettings.from_stored(
            {"player_skin": "  Cover_Card  "}
        )
        self.assertEqual(settings.player_skin, "cover_card")

    def test_a_skin_survives_a_round_trip(self) -> None:
        for skin in ("modern", "cassette", "classic", "minimal_ring",
                     "cover_card"):
            with self.subTest(skin=skin):
                settings = panel_state.PanelSettings().with_value(
                    panel_state.SETTING_PLAYER_SKIN, skin
                )
                self.assertEqual(settings.player_skin, skin)
                self.assertEqual(
                    panel_state.PanelSettings.from_stored(
                        settings.as_stored()
                    ),
                    settings,
                )

    def test_zero_screen_off_means_never(self) -> None:
        settings = panel_state.PanelSettings.from_stored(
            {"screen_off_seconds": 0}
        )
        self.assertEqual(settings.screen_off_seconds, 0)

    def test_unusable_values_fall_back(self) -> None:
        settings = panel_state.PanelSettings.from_stored(
            {"poll_interval_ms": "soon", "screen_off_seconds": None}
        )
        self.assertEqual(settings.poll_interval_ms, 1000)
        self.assertEqual(settings.screen_off_seconds, 30)

    def test_one_value_is_replaced_and_revalidated(self) -> None:
        settings = panel_state.PanelSettings().with_value(
            panel_state.SETTING_POLL_INTERVAL, 10
        )
        self.assertEqual(settings.poll_interval_ms, 500)
        self.assertEqual(settings.playlist_poll_interval_ms, 60000)


class CommandTests(unittest.TestCase):
    """Verify the timestamped command channel a polling client reads."""

    def test_no_command_is_sent_before_one_is_issued(self) -> None:
        state = panel_state.PanelState()
        self.assertEqual(state.commands.as_payload(), {})

    def test_display_command_carries_state_and_moment(self) -> None:
        state = panel_state.PanelState()
        state.request_display(False, at=1700)
        self.assertEqual(
            state.commands.as_payload()["display"],
            {"state": "off", "at": 1700},
        )

    def test_display_command_updates_the_switch_optimistically(self) -> None:
        state = panel_state.PanelState()
        state.request_display(True, at=1700)
        self.assertTrue(state.status.display_on)
        self.assertTrue(state.status.display_known)

    def test_brightness_is_clamped_before_it_is_sent(self) -> None:
        state = panel_state.PanelState()
        state.request_brightness(400, at=1700)
        self.assertEqual(
            state.commands.as_payload()["brightness"],
            {"value": 100, "at": 1700},
        )

    def test_restart_only_carries_a_moment(self) -> None:
        state = panel_state.PanelState()
        state.request_restart(at=1700)
        self.assertEqual(
            state.commands.as_payload()["restart"], {"at": 1700}
        )

    def test_a_later_command_replaces_the_earlier_one(self) -> None:
        state = panel_state.PanelState()
        state.request_display(False, at=1700)
        state.request_display(True, at=1800)
        self.assertEqual(
            state.commands.as_payload()["display"],
            {"state": "on", "at": 1800},
        )


class PageCommandTests(unittest.TestCase):
    """Verify that only a page the clients know can be requested."""

    def test_a_known_page_is_sent(self) -> None:
        state = panel_state.PanelState()
        self.assertTrue(state.request_page("room", at=1700))
        self.assertEqual(
            state.commands.as_payload()["page"],
            {"value": "room", "at": 1700},
        )
        self.assertEqual(state.status.page, "room")

    def test_an_unknown_page_is_refused(self) -> None:
        state = panel_state.PanelState()
        self.assertFalse(state.request_page("settings", at=1700))
        self.assertEqual(state.commands.as_payload(), {})
        self.assertEqual(state.status.page, "")

    def test_every_offered_page_is_accepted(self) -> None:
        for page in panel_state.PAGES:
            state = panel_state.PanelState()
            self.assertTrue(state.request_page(page, at=1))


class UpdateCommandTests(unittest.TestCase):
    """Verify the command that installs a firmware, and what it leaves behind.

    This is the state machine the update entity draws its four faces from —
    up to date, available, installing, failed — so it is tested here, where
    no Home Assistant runtime is needed to reach it.
    """

    def test_the_command_carries_a_version_and_a_moment_only(self) -> None:
        # No address, no digest, no nonce. The config sensor is an entity:
        # its attributes are readable by every account in the installation.
        state = panel_state.PanelState()
        self.assertTrue(state.request_update("0.6.0", at=1700))
        self.assertEqual(
            state.commands.as_payload()["update"],
            {"version": "0.6.0", "at": 1700},
        )

    def test_no_update_command_is_sent_before_one_is_asked_for(self) -> None:
        state = panel_state.PanelState()
        self.assertNotIn("update", state.commands.as_payload())

    def test_a_version_that_could_not_be_one_is_refused(self) -> None:
        state = panel_state.PanelState()
        for version in ("", "   ", "0" * 33):
            with self.subTest(version=version):
                self.assertFalse(state.request_update(version, at=1700))
                self.assertNotIn("update", state.commands.as_payload())

    def test_a_later_request_replaces_the_earlier_one(self) -> None:
        state = panel_state.PanelState()
        state.request_update("0.6.0", at=1700)
        state.request_update("0.7.0", at=1800)
        self.assertEqual(
            state.commands.as_payload()["update"],
            {"version": "0.7.0", "at": 1800},
        )

    def test_nothing_is_installing_until_something_is_asked_for(self) -> None:
        state = panel_state.PanelState()
        self.assertFalse(state.update_in_progress(now=0.0))

    def test_a_request_reads_as_installing(self) -> None:
        state = panel_state.PanelState()
        state.request_update("0.6.0", at=1700, now=0.0)
        self.assertTrue(state.update_in_progress(now=60.0))

    def test_the_panel_reporting_the_new_build_ends_it(self) -> None:
        # The only thing that can say an update finished: the device is
        # unreachable for the whole of one and says nothing about it after.
        state = panel_state.PanelState()
        state.request_update("0.6.0", at=1700, now=0.0)
        state.apply_report({"version": "0.6.0"}, now=30.0, wall=30.0)
        self.assertFalse(state.update_in_progress(now=31.0))

    def test_the_panel_reporting_the_old_build_does_not(self) -> None:
        # A report arrives every minute, and one from before the device even
        # started the download must not be read as an install that finished.
        state = panel_state.PanelState()
        state.request_update("0.6.0", at=1700, now=0.0)
        state.apply_report({"version": "0.5.1"}, now=30.0, wall=30.0)
        self.assertTrue(state.update_in_progress(now=31.0))

    def test_an_install_that_never_finishes_stops_being_one(self) -> None:
        # What the update entity shows as a failure: the window closes, the
        # panel is on the build it was on, and the update is pending again.
        state = panel_state.PanelState()
        state.request_update("0.6.0", at=1700, now=0.0)
        self.assertFalse(
            state.update_in_progress(
                now=panel_state.UPDATE_TIMEOUT_SECONDS + 1.0
            )
        )


class UptimeTests(unittest.TestCase):
    """Verify that the start time stays still while the panel does."""

    def test_the_start_time_is_derived_from_the_uptime(self) -> None:
        state = panel_state.PanelState()
        state.apply_report({"uptime_seconds": 600}, now=1.0, wall=10_000.0)
        self.assertEqual(state.started_at, 9400.0)

    def test_a_small_drift_does_not_move_the_start_time(self) -> None:
        state = panel_state.PanelState()
        state.apply_report({"uptime_seconds": 600}, now=1.0, wall=10_000.0)
        # A second later the tablet reports the same second of uptime; the
        # implied start moved by one second, which is rounding, not a restart.
        state.apply_report({"uptime_seconds": 600}, now=2.0, wall=10_001.0)
        self.assertEqual(state.started_at, 9400.0)

    def test_a_restart_moves_the_start_time(self) -> None:
        state = panel_state.PanelState()
        state.apply_report({"uptime_seconds": 600}, now=1.0, wall=10_000.0)
        state.apply_report({"uptime_seconds": 5}, now=2.0, wall=10_010.0)
        self.assertEqual(state.started_at, 10_005.0)

    def test_no_uptime_means_no_start_time(self) -> None:
        state = panel_state.PanelState()
        state.apply_report({"uptime_seconds": -5}, now=1.0, wall=10_000.0)
        self.assertIsNone(state.started_at)
        state.apply_report({}, now=2.0, wall=10_000.0)
        self.assertIsNone(state.started_at)

    def test_the_arrival_time_is_recorded(self) -> None:
        state = panel_state.PanelState()
        state.apply_report({}, now=1.0, wall=10_000.0)
        self.assertEqual(state.reported_wall_at, 10_000.0)


class StatusReportTests(unittest.TestCase):
    """Verify that a report from the tablet is validated, not trusted."""

    def test_full_report(self) -> None:
        status = panel_state.PanelStatus.from_report(
            {
                "battery": {
                    "available": True,
                    "percent": 82,
                    "charging": True,
                },
                "display": {"available": True, "on": True, "brightness": 55},
                "version": "0.3.0",
                "contract_version": 4,
                "page": "room",
                "uptime_seconds": 4210,
                "wifi_dbm": -53,
                "temperature_c": 31.5,
                "editor_url": "http://192.168.1.105:8730/",
            }
        )
        self.assertEqual(status.battery_percent, 82)
        self.assertTrue(status.battery_charging)
        self.assertTrue(status.display_on)
        self.assertTrue(status.display_known)
        self.assertEqual(status.brightness, 55)
        self.assertEqual(status.app_version, "0.3.0")
        self.assertEqual(status.contract_version, 4)
        self.assertEqual(status.page, "room")
        self.assertEqual(status.uptime_seconds, 4210)
        self.assertEqual(status.wifi_dbm, -53)
        self.assertEqual(status.temperature_c, 31.5)
        self.assertEqual(status.editor_url, "http://192.168.1.105:8730/")

    def test_empty_report_reads_as_nothing_known(self) -> None:
        status = panel_state.PanelStatus.from_report({})
        self.assertEqual(status.battery_percent, -1)
        self.assertFalse(status.display_known)
        self.assertEqual(status.brightness, -1)
        self.assertEqual(status.page, "")
        self.assertEqual(status.contract_version, 0)
        self.assertEqual(status.editor_url, "")
        self.assertIsNone(status.uptime_seconds)
        self.assertIsNone(status.wifi_dbm)
        self.assertIsNone(status.temperature_c)

    def test_a_report_without_a_contract_version_reads_as_none(self) -> None:
        """Every panel build from before the field existed sends nothing."""
        status = panel_state.PanelStatus.from_report({"version": "0.3.1"})
        self.assertEqual(status.contract_version, 0)

    def test_an_unusable_contract_version_reads_as_none(self) -> None:
        for value in ("four", 0, -3, True, None):
            with self.subTest(value=value):
                status = panel_state.PanelStatus.from_report(
                    {"contract_version": value}
                )
                self.assertEqual(status.contract_version, 0)

    def test_the_board_is_read_from_the_report(self) -> None:
        for board in ("esp32-s3-4848s040", "waveshare-s3-touch-lcd-4.3"):
            with self.subTest(board=board):
                status = panel_state.PanelStatus.from_report({"board": board})
                self.assertEqual(status.board, board)

    def test_a_panel_that_names_no_board_is_silent(self) -> None:
        for report in ({}, {"board": None}, {"board": ""}):
            with self.subTest(report=report):
                status = panel_state.PanelStatus.from_report(report)
                self.assertEqual(status.board, "")

    def test_an_unusable_board_is_not_taken_for_silence(self) -> None:
        # Silence is what an older 480x480 panel sends and is given firmware.
        # The name is also shown to a person in a repair issue.
        for value in (
            0, 43, True, False, [], {},
            " ", "ESP32", "a b", "board`", "[x](http://y)", "\u00e9sp32", "a" * 65,
        ):
            with self.subTest(value=value):
                status = panel_state.PanelStatus.from_report({"board": value})
                self.assertEqual(status.board, panel_state.BOARD_UNREADABLE)

    def test_the_release_number_is_not_the_contract_version(self) -> None:
        """They answer different questions and are read separately."""
        status = panel_state.PanelStatus.from_report(
            {"version": "0.4.0", "contract_version": 5}
        )
        self.assertEqual(status.app_version, "0.4.0")
        self.assertEqual(status.contract_version, 5)

    def test_an_editor_address_survives_a_report(self) -> None:
        for url in (
            "http://192.168.1.105:8730/",
            "https://tablet.local:8730/",
            "http://tablet-kitchen:8730/",
        ):
            with self.subTest(url=url):
                status = panel_state.PanelStatus.from_report(
                    {"editor_url": url}
                )
                self.assertEqual(status.editor_url, url)

    def test_a_panel_that_serves_no_editor_reports_no_address(self) -> None:
        """A tablet with `web_port=0`, and every client that has none."""
        status = panel_state.PanelStatus.from_report({"version": "0.4.0"})
        self.assertEqual(status.editor_url, "")

    def test_an_address_that_could_not_be_an_editor_is_dropped(self) -> None:
        # It becomes a link Home Assistant offers to click, on the strength
        # of one HTTP request, so the shape is checked narrowly.
        for url in (
            "javascript:alert(1)",
            "file:///etc/passwd",
            "homeassistant://navigate/lovelace",
            "192.168.1.105:8730",
            "http://",
            "http://user:secret@192.168.1.105:8730/",
            "http://192.168.1.105:8730/ and more",
            "http://" + "a" * 300 + "/",
            "   ",
            8730,
            None,
            True,
        ):
            with self.subTest(url=url):
                status = panel_state.PanelStatus.from_report(
                    {"editor_url": url}
                )
                self.assertEqual(status.editor_url, "")

    def test_a_page_this_installation_does_not_have_is_dropped(self) -> None:
        # A newer client reporting a page Home Assistant has no option for
        # would otherwise put the select entity into an invalid state.
        status = panel_state.PanelStatus.from_report({"page": "settings"})
        self.assertEqual(status.page, "")

    def test_diagnostics_outside_their_range_are_discarded(self) -> None:
        status = panel_state.PanelStatus.from_report(
            {"wifi_dbm": 40, "temperature_c": 900}
        )
        self.assertIsNone(status.wifi_dbm)
        self.assertIsNone(status.temperature_c)

    def test_diagnostics_of_the_wrong_type_are_discarded(self) -> None:
        status = panel_state.PanelStatus.from_report(
            {"wifi_dbm": "-53 dBm", "temperature_c": True}
        )
        self.assertIsNone(status.wifi_dbm)
        self.assertIsNone(status.temperature_c)

    def test_a_battery_that_is_not_available_reports_no_charge(self) -> None:
        status = panel_state.PanelStatus.from_report(
            {"battery": {"available": False, "percent": 82, "charging": True}}
        )
        self.assertEqual(status.battery_percent, -1)
        self.assertFalse(status.battery_charging)

    def test_impossible_values_are_discarded(self) -> None:
        status = panel_state.PanelStatus.from_report(
            {
                "battery": {"available": True, "percent": 180},
                "display": {"available": True, "brightness": "bright"},
            }
        )
        self.assertEqual(status.battery_percent, -1)
        self.assertEqual(status.brightness, -1)

    def test_a_malformed_section_is_ignored(self) -> None:
        status = panel_state.PanelStatus.from_report(
            {"battery": "82%", "display": None}
        )
        self.assertEqual(status.battery_percent, -1)
        self.assertFalse(status.display_known)

    def test_a_truthy_value_is_not_a_flag(self) -> None:
        # A client sending 1 rather than true must not turn a charger on.
        status = panel_state.PanelStatus.from_report(
            {"battery": {"available": 1, "percent": 50, "charging": 1}}
        )
        self.assertEqual(status.battery_percent, -1)


class PresenceTests(unittest.TestCase):
    """Verify when a panel stops being believed."""

    def test_a_panel_that_never_reported_is_offline(self) -> None:
        self.assertFalse(panel_state.PanelState().is_online())

    def test_a_recent_report_is_online(self) -> None:
        state = panel_state.PanelState()
        state.apply_report({}, now=1000.0)
        self.assertTrue(state.is_online(now=1010.0))

    def test_an_old_report_is_offline(self) -> None:
        state = panel_state.PanelState()
        state.apply_report({}, now=1000.0)
        self.assertFalse(
            state.is_online(now=1000.0 + panel_state.REPORT_TIMEOUT_SECONDS)
        )


class ListenerTests(unittest.TestCase):
    """Verify that every change reaches the entities."""

    def test_listeners_are_called_and_can_be_removed(self) -> None:
        state = panel_state.PanelState()
        calls: list[int] = []
        remove = state.add_listener(lambda: calls.append(1))

        state.set_setting(panel_state.SETTING_SCREEN_OFF, 60)
        state.request_restart(at=1)
        state.apply_report({}, now=1.0)
        self.assertEqual(len(calls), 3)

        remove()
        state.request_restart(at=2)
        self.assertEqual(len(calls), 3)

    def test_a_report_does_not_disturb_the_config_sensor(self) -> None:
        # The config sensor subscribes separately: what a tablet reports back
        # changes nothing the tablet needs to read.
        state = panel_state.PanelState()
        entity: list[int] = []
        config: list[int] = []
        state.add_listener(lambda: entity.append(1))
        state.add_config_listener(lambda: config.append(1))

        state.apply_report({}, now=1.0)
        state.notify()
        self.assertEqual(len(entity), 2)
        self.assertEqual(config, [])

        state.request_restart(at=1)
        self.assertEqual(len(entity), 3)
        self.assertEqual(len(config), 1)

    def test_an_unchanged_setting_notifies_nobody(self) -> None:
        state = panel_state.PanelState()
        calls: list[int] = []
        state.add_listener(lambda: calls.append(1))
        state.set_setting(
            panel_state.SETTING_POLL_INTERVAL,
            state.settings.poll_interval_ms,
        )
        self.assertEqual(calls, [])


class PayloadTests(unittest.TestCase):
    """Verify the block a panel reads from its config sensor."""

    def test_payload_carries_settings_and_commands(self) -> None:
        state = panel_state.PanelState()
        state.request_display(False, at=1700)
        payload = state.as_payload()
        self.assertEqual(
            payload["settings"][panel_state.SETTING_SCREEN_OFF], 30
        )
        self.assertEqual(payload["commands"]["display"]["state"], "off")


class DiagnosticsReportTests(unittest.TestCase):
    """Verify the optional diagnostics block of contract version 9.

    These seven readings were ESPHome diagnostic entities until that version.
    They now arrive in the status report, which comes from the device over
    HTTP, so every one of them is validated here rather than trusted: a panel
    running a broken build must not be able to put a nonsense value into a
    Home Assistant sensor.
    """

    GOOD = {
        "heap_free": 142336,
        "heap_max_block": 65524,
        "heap_min_free": 118220,
        "heap_fragmentation": 54,
        "psram_free": 6291456,
        "loop_time": 38,
        "http_ms": 210,
        "parse_ms": 12,
        "display_fps": 30.4,
        "display_desyncs": 0,
        "display_flushes": 214,
        "display_jitter_us": 180,
        "reset_reason": "Software reset CPU",
    }

    def _status(self, diagnostics):
        return panel_state.PanelStatus.from_report(
            {"panel_id": "abc", "diagnostics": diagnostics}
        )

    def test_a_good_block_is_read_whole(self) -> None:
        status = self._status(self.GOOD)
        self.assertEqual(status.heap_free, 142336)
        self.assertEqual(status.heap_max_block, 65524)
        self.assertEqual(status.heap_min_free, 118220)
        self.assertEqual(status.heap_fragmentation, 54)
        self.assertEqual(status.psram_free, 6291456)
        self.assertEqual(status.loop_time, 38)
        self.assertEqual(status.http_ms, 210)
        self.assertEqual(status.parse_ms, 12)
        self.assertEqual(status.display_fps, 30.4)
        self.assertEqual(status.display_desyncs, 0)
        self.assertEqual(status.display_flushes, 214)
        self.assertEqual(status.display_jitter_us, 180)
        self.assertEqual(status.reset_reason, "Software reset CPU")

    def test_a_client_with_no_display_of_its_own_reports_none(self) -> None:
        # A panel whose screen is refreshed by hardware it does not manage has
        # nothing to say about frames, and must not be given three sensors
        # that read zero for the life of the installation.
        status = self._status({"heap_free": 1024})
        self.assertIsNone(status.display_fps)
        self.assertIsNone(status.display_desyncs)
        self.assertIsNone(status.display_flushes)
        self.assertIsNone(status.display_jitter_us)

    def test_a_desync_count_of_zero_is_a_reading(self) -> None:
        # Zero is the healthy answer and the point of the sensor. It must
        # survive as 0.0 rather than falling through a truthiness test to
        # "not reported", which would hide exactly the good news.
        self.assertEqual(self._status({"display_desyncs": 0}).
                         display_desyncs, 0)

    def test_display_readings_past_the_hardware_are_discarded(self) -> None:
        status = self._status(
            dict(
                self.GOOD,
                display_fps=241,
                display_desyncs=100001,
                display_flushes=1000001,
                display_jitter_us=1000001,
            )
        )
        self.assertIsNone(status.display_fps)
        self.assertIsNone(status.display_desyncs)
        self.assertIsNone(status.display_flushes)
        self.assertIsNone(status.display_jitter_us)

    def test_negative_display_readings_are_discarded(self) -> None:
        status = self._status(dict(self.GOOD, display_fps=-1,
                                   display_jitter_us=-1))
        self.assertIsNone(status.display_fps)
        self.assertIsNone(status.display_jitter_us)

    def test_a_report_with_no_block_reports_nothing(self) -> None:
        """A client that cannot measure them omits the block entirely."""
        status = panel_state.PanelStatus.from_report({"panel_id": "abc"})
        self.assertIsNone(status.heap_free)
        self.assertIsNone(status.loop_time)
        self.assertEqual(status.reset_reason, "")

    def test_a_block_that_is_not_an_object_is_ignored(self) -> None:
        for value in ("", [], 5, None, True):
            with self.subTest(value=value):
                self.assertIsNone(self._status(value).heap_free)

    def test_a_partial_block_is_accepted(self) -> None:
        """A client sends what it can measure and omits the rest."""
        status = self._status({"heap_free": 1024})
        self.assertEqual(status.heap_free, 1024)
        self.assertIsNone(status.psram_free)

    def test_negative_values_are_discarded(self) -> None:
        status = self._status(dict(self.GOOD, heap_free=-1, loop_time=-1))
        self.assertIsNone(status.heap_free)
        self.assertIsNone(status.loop_time)

    def test_values_past_the_hardware_are_discarded(self) -> None:
        # An ESP32-S3 cannot have 64 MiB of heap free. A report that says so
        # is a broken client rather than a discovery.
        status = self._status(
            dict(self.GOOD, heap_free=99999999, psram_free=99999999999)
        )
        self.assertIsNone(status.heap_free)
        self.assertIsNone(status.psram_free)

    def test_fragmentation_is_a_percentage(self) -> None:
        self.assertEqual(self._status({"heap_fragmentation": 0}).
                         heap_fragmentation, 0)
        self.assertEqual(self._status({"heap_fragmentation": 100}).
                         heap_fragmentation, 100)
        self.assertIsNone(
            self._status({"heap_fragmentation": 101}).heap_fragmentation
        )

    def test_a_loop_time_longer_than_a_minute_is_discarded(self) -> None:
        self.assertIsNone(self._status({"loop_time": 60001}).loop_time)

    def test_values_of_the_wrong_type_are_discarded(self) -> None:
        for value in ("142336", None, [1], {}, True):
            with self.subTest(value=value):
                self.assertIsNone(self._status({"heap_free": value}).heap_free)

    def test_a_reset_reason_is_trimmed_and_bounded(self) -> None:
        # It becomes the state of a sensor, and a Home Assistant state is
        # limited to 255 characters.
        status = self._status({"reset_reason": "  " + "x" * 200 + "  "})
        self.assertEqual(len(status.reset_reason), 64)

    def test_a_reset_reason_that_is_not_text_is_dropped(self) -> None:
        for value in (5, None, ["reset"], True):
            with self.subTest(value=value):
                self.assertEqual(self._status({"reset_reason": value}).
                                 reset_reason, "")

    def test_one_bad_key_does_not_take_the_others_with_it(self) -> None:
        status = self._status(dict(self.GOOD, heap_free="lots"))
        self.assertIsNone(status.heap_free)
        self.assertEqual(status.psram_free, 6291456)

    def test_the_rest_of_the_report_is_unaffected(self) -> None:
        """The block is additive: version 8 sends none and is still valid."""
        report = {
            "panel_id": "abc",
            "version": "0.6.2",
            "contract_version": 8,
            "battery": {"available": True, "percent": 82},
        }
        status = panel_state.PanelStatus.from_report(report)
        self.assertEqual(status.battery_percent, 82)
        self.assertEqual(status.contract_version, 8)
        self.assertIsNone(status.heap_free)


if __name__ == "__main__":
    unittest.main()
