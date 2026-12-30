"""Both panels have to follow their config sensor when it is renamed.

A panel stores the entity ID of its config sensor at pairing and asks for it
by name for ever. Home Assistant changes that ID when somebody names the
device or picks a room for it, which is the first thing a person does after
adding one, and from then on every poll answered 404: no config, no commands,
and a layout editor showing raw card ids. The answer to a status report names
the current ID, and these tests are about what each client does with it.

They read the sources rather than compile them, because what they guard
against builds perfectly well: an answer nobody captures, an ID written to
flash once a minute, or a request started from inside another one.
"""

from __future__ import annotations

from pathlib import Path
import re
import unittest

REPO = Path(__file__).parents[1]
PAIRED = REPO / "firmware" / "media-controller-paired.yaml"
T560 = REPO / "clients" / "t560" / "src"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _block(source: str, name: str) -> str:
    """Return one global's or script's block, up to the next one."""
    start = source.index(f"  - id: {name}\n")
    ends = [
        found
        for found in (
            source.find("\n  - id: ", start + 1),
            source.find("\n# -----", start + 1),
        )
        if found != -1
    ]
    return source[start : min(ends) if ends else len(source)]


def _function(source: str, name: str) -> str:
    """Return the body of one C function, from its definition to its end."""
    match = re.search(rf"^[^\n;]*\b{name}\([^;{{]*\)\n{{", source, re.MULTILINE)
    assert match is not None, name
    return source[match.start() : source.index("\n}\n", match.start())]


class Esp32Tests(unittest.TestCase):
    """The firmware both boards share."""

    def setUp(self) -> None:
        self.source = _read(PAIRED)
        self.report = _block(self.source, "report_status")
        self.answer = self.report[self.report.index("on_response:") :]

    def test_the_answer_is_captured_in_a_small_buffer(self) -> None:
        self.assertIn("capture_response: true", self.report)
        self.assertNotIn("capture_response: false", self.report)
        size = int(
            re.search(r"max_response_buffer_size: (\d+)", self.report)[1]
        )
        # An entity ID may be 255 characters. The buffer is allocated at its
        # full size on every report, so it is not simply made large.
        longest = '{"status":"ok","config_entity":"' + "a" * 255 + '"}'
        self.assertGreaterEqual(size, len(longest))
        self.assertLessEqual(size, 1024)

    def test_an_accepted_report_still_confirms_the_image(self) -> None:
        # Rollback hangs off this, so it keeps its own condition and runs
        # before anything that can return early.
        confirm = self.answer.index("id(confirm_boot)->execute();")
        guard = " ".join(self.answer[:confirm].split())
        self.assertTrue(
            guard.endswith(
                "if (response->status_code >= 200 && "
                "response->status_code < 300) {"
            )
        )
        self.assertLess(confirm, self.answer.index('"config_entity"'))

    def test_only_a_whole_answer_is_read(self) -> None:
        # json_field returns a value whose closing quote never arrived, and a
        # cut-off entity ID still looks like an entity ID.
        parsed = self.answer.index("id(json_field)(body,")
        self.assertLess(
            self.answer.index("if (response->status_code != 200) return;"),
            parsed,
        )
        self.assertLess(self.answer.index("body[end] != '}'"), parsed)

    def test_an_unchanged_or_absent_id_is_never_stored(self) -> None:
        # The restoring global writes to flash when its value moves.
        store = self.answer.index("id(config_entity) = entity;")
        self.assertLess(
            self.answer.index(
                "if (entity.empty() || entity == id(config_entity))"
            ),
            store,
        )
        self.assertEqual(self.answer.count("id(config_entity) = "), 1)

    def test_only_a_plausible_id_is_stored(self) -> None:
        store = self.answer.index("id(config_entity) = entity;")
        checks = self.answer[:store]
        self.assertIn('prefix = "sensor.";', checks)
        self.assertIn('"abcdefghijklmnopqrstuvwxyz0123456789_"', checks)
        # A longer one would not survive a reboot.
        limit = int(re.search(r"entity\.size\(\) > (\d+)", checks)[1])
        stored = _block(self.source, "config_entity")
        self.assertIn("restore_value: true", stored)
        self.assertIn(f"max_restore_data_length: {limit}\n", stored)

    def test_the_sensor_is_read_by_the_poll_cycle(self) -> None:
        # The report's own connection is still open in its handler, so no
        # second blocking request may start there. The clock is made overdue
        # instead, by more than the longest interval the cycle can be on.
        self.assertNotIn("http_request.", self.answer)
        self.assertNotIn("ui_load_room_config", self.answer)
        back = int(
            re.search(r"id\(last_poll_ms\) = millis\(\) - (\d+);", self.answer)[
                1
            ]
        )
        slowest = int(
            re.search(r"if \(ms > (\d+)\) ms = \1;\s+id\(poll_interval_ms\)",
                      self.source)[1]
        )
        fallback = int(
            re.search(r"PUSH_FALLBACK_MS = (\d+);", self.source)[1]
        )
        self.assertGreater(back, max(slowest, fallback))

    def test_a_panel_reports_at_boot_and_every_minute(self) -> None:
        # This is how long a panel can go on asking for the old ID.
        cycle = self.source[self.source.index("THE POLL CYCLE") :]
        due = cycle[: cycle.rindex("id(report_status)->execute();")]
        self.assertIn("id(last_report_ms) == 0 ||", due)
        self.assertIn("now - id(last_report_ms) >= 60000", due)

    def test_slow_polls_cannot_keep_the_report_from_going(self) -> None:
        # The report above waits for a tick the polls did not use. Polls that
        # take longer than their interval use every one, and a panel asking
        # for a sensor that is gone on weak Wi-Fi is exactly that panel.
        cycle = self.source[self.source.index("THE POLL CYCLE") :]
        overdue = re.search(
            r"if \(now - id\(last_report_ms\) >= (\d+)\) \{\s+"
            r"id\(last_report_ms\) = now;\s+"
            r"id\(report_status\)->execute\(\);\s+return;",
            cycle,
        )
        self.assertIsNotNone(overdue)
        self.assertLess(overdue.start(), cycle.index("bool spent = false;"))
        # Later than the ordinary one, so that it takes a tick from the
        # screen only when the ordinary one could not run.
        self.assertGreater(int(overdue[1]), 60000)
        self.assertLessEqual(int(overdue[1]), 90000)


class T560Tests(unittest.TestCase):
    """The tablet's wiring; its own C tests cover the decision itself."""

    def test_the_answer_to_a_report_is_read(self) -> None:
        source = _read(T560 / "application.c")
        self.assertIn(
            "status_report_finished", _function(source, "report_status")
        )
        answer = _function(source, "status_report_finished")
        self.assertIn("status_code != 200", answer)
        self.assertIn("app_config_adopt_config_entity(", answer)
        self.assertIn("poll_states(application);", answer)

    def test_a_request_in_flight_owns_its_entity(self) -> None:
        # Adopting a new ID frees the old one, which the request that is
        # still out for it goes on to print.
        source = _read(T560 / "application.c")
        self.assertIn(
            "request->entity = g_strdup(entity);",
            _function(source, "start_state_request"),
        )
        self.assertIn(
            "g_free(request->entity);", _function(source, "poll_request_free")
        )
        self.assertIn(
            "parse_request->entity = g_strdup(request->entity);",
            _function(source, "state_finished"),
        )

    def test_a_panel_without_a_layout_reports_too(self) -> None:
        # It has no interface and so no status timer, and the report is the
        # only way it can learn that the ID it waits on is gone.
        polling = _function(_read(T560 / "application.c"), "poll_states")
        waiting = polling[polling.index("application->ui == NULL") :]
        self.assertIn(
            "now >= application->next_status_report_us", waiting[:120]
        )
        self.assertIn("report_status(application);", waiting)

    def test_an_id_from_the_configuration_file_wins(self) -> None:
        source = _read(T560 / "app_config.c")
        self.assertIn(
            "config->config_entity_pinned = config->config_entity != NULL;",
            _function(source, "load_key_file"),
        )
        self.assertIn(
            "config->config_entity_pinned",
            _function(source, "app_config_adopt_config_entity"),
        )


if __name__ == "__main__":
    unittest.main()
