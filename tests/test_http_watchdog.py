"""A slow network must not restart a panel.

The task watchdog resets the device after five seconds without a feed, and an
http_request blocks the main loop for as long as it takes. A request that
cannot connect returns without feeding the watchdog, so the two the poll cycle
makes in one tick could add up to six seconds, and a name that does not
resolve takes seven by itself. `watchdog_timeout` gives each request an
allowance of its own. It is checked here because leaving it out compiles, and
works, until the Wi-Fi is weak.
"""

from __future__ import annotations

from pathlib import Path
import re
import unittest

FIRMWARE = Path(__file__).parents[1] / "firmware"
UI = FIRMWARE / "media-controller-ui.yaml"

# What ESPHome builds CONFIG_ESP_TASK_WDT_TIMEOUT_S with when a configuration
# names no other value, and none here does.
TASK_WATCHDOG_SECONDS = 5

# lwIP asks a DNS server four times, waiting 1, 1, 2 and 3 seconds, and
# ESP-IDF configures up to three servers. `timeout` does not bound this.
LOOKUP_SECONDS = 3 * (1 + 1 + 2 + 3)


def _seconds(block: str, key: str) -> float:
    match = re.search(rf"^  {key}: (\d+)(ms|s)$", block, re.MULTILINE)
    assert match is not None, f"http_request has no {key}"
    return int(match[1]) / (1000 if match[2] == "ms" else 1)


class HttpWatchdogTests(unittest.TestCase):
    """The one http_request block both boards are built with."""

    def setUp(self) -> None:
        source = UI.read_text(encoding="utf-8")
        match = re.search(
            r"^http_request:\n((?:  .*\n)+)", source, re.MULTILINE
        )
        assert match is not None
        self.block = match[1]

    def test_the_allowance_is_longer_than_the_timeout(self) -> None:
        timeout = _seconds(self.block, "timeout")
        allowance = _seconds(self.block, "watchdog_timeout")
        self.assertGreater(allowance, timeout)
        self.assertGreater(allowance, TASK_WATCHDOG_SECONDS)

    def test_the_allowance_covers_one_whole_request(self) -> None:
        # Looking the name up, connecting, and sending. Waiting for the answer
        # starts from a fresh feed.
        timeout = _seconds(self.block, "timeout")
        self.assertGreater(
            _seconds(self.block, "watchdog_timeout"),
            LOOKUP_SECONDS + 2 * timeout,
        )

    def test_nothing_else_configures_the_client(self) -> None:
        # A second block would be merged over this one, for one board only.
        for path in sorted(FIRMWARE.glob("*.yaml")) + sorted(
            (FIRMWARE / "boards").glob("*.yaml")
        ):
            if path == UI or path.name.endswith(".local.yaml"):
                continue
            with self.subTest(file=path.name):
                self.assertNotRegex(
                    path.read_text(encoding="utf-8"),
                    re.compile(r"^http_request:", re.MULTILINE),
                )


if __name__ == "__main__":
    unittest.main()
