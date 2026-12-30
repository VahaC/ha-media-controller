import functools
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from unittest import mock


SCRIPT = Path(__file__).parents[1] / "scripts" / "t560-power-button.py"
SPEC = importlib.util.spec_from_file_location("power_button", SCRIPT)
POWER_BUTTON = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(POWER_BUTTON)


class ScreenOffSecondsTest(unittest.TestCase):
    """config.ini is the fallback a tablet uses before it reaches Home
    Assistant, so it keeps its own rules."""

    def read(self, contents):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.ini"
            path.write_text(contents, encoding="utf-8")
            return POWER_BUTTON.config_screen_off(str(path))

    def test_reads_the_configured_timeout(self):
        self.assertEqual(self.read("[panel]\nscreen_off_seconds=45\n"), 45)

    def test_zero_disables_automatic_screen_off(self):
        self.assertEqual(self.read("[panel]\nscreen_off_seconds=0\n"), 0)
        self.assertEqual(self.read("[panel]\nscreen_off_seconds=-10\n"), 0)

    def test_clamps_out_of_range_values(self):
        self.assertEqual(
            self.read("[panel]\nscreen_off_seconds=1\n"),
            POWER_BUTTON.MIN_SCREEN_OFF_SECONDS,
        )
        self.assertEqual(
            self.read("[panel]\nscreen_off_seconds=99999\n"),
            POWER_BUTTON.MAX_SCREEN_OFF_SECONDS,
        )

    def test_falls_back_to_the_default(self):
        self.assertEqual(
            self.read("[panel]\npoll_interval_ms=1000\n"),
            POWER_BUTTON.DEFAULT_SCREEN_OFF_SECONDS,
        )
        self.assertEqual(
            self.read("[panel]\nscreen_off_seconds=soon\n"),
            POWER_BUTTON.DEFAULT_SCREEN_OFF_SECONDS,
        )
        self.assertEqual(
            POWER_BUTTON.config_screen_off("/nonexistent/config.ini"),
            POWER_BUTTON.DEFAULT_SCREEN_OFF_SECONDS,
        )


class HomeAssistantScreenOffTest(unittest.TestCase):
    """The timeout Home Assistant owns is read out of the panel's own cache,
    so the two processes cannot hold different ideas of it."""

    def read(self, contents):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "layout.json"
            path.write_text(contents, encoding="utf-8")
            return POWER_BUTTON.home_assistant_screen_off(str(path))

    def payload(self, settings):
        return json.dumps({"attributes": {"settings": settings}})

    def test_reads_the_setting(self):
        self.assertEqual(
            self.read(self.payload({"screen_off_seconds": 90})), 90
        )

    def test_zero_disables_automatic_screen_off(self):
        self.assertEqual(
            self.read(self.payload({"screen_off_seconds": 0})), 0
        )

    def test_clamps_out_of_range_values(self):
        self.assertEqual(
            self.read(self.payload({"screen_off_seconds": 2})),
            POWER_BUTTON.MIN_SCREEN_OFF_SECONDS,
        )

    def test_no_setting_means_config_ini_decides(self):
        self.assertIsNone(self.read(self.payload({})))
        self.assertIsNone(self.read(json.dumps({"attributes": {}})))
        self.assertIsNone(self.read("{}"))

    def test_an_unusable_cache_means_config_ini_decides(self):
        self.assertIsNone(self.read("not json"))
        self.assertIsNone(self.read("[]"))
        self.assertIsNone(
            self.read(self.payload({"screen_off_seconds": "soon"}))
        )
        self.assertIsNone(
            self.read(self.payload({"screen_off_seconds": True}))
        )
        self.assertIsNone(
            POWER_BUTTON.home_assistant_screen_off("/nonexistent/layout.json")
        )


class PlaybackSettingTest(unittest.TestCase):
    """Whether the timeout applies during music, and whether music plays,
    arrive in the same cached payload as the timeout itself."""

    # What this tablet did before the payload carried either.
    UNCHANGED = (True, False)

    def read(self, attributes):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "layout.json"
            path.write_text(
                attributes if isinstance(attributes, str)
                else json.dumps({"attributes": attributes}),
                encoding="utf-8",
            )
            return POWER_BUTTON.home_assistant_playback(str(path))

    def test_reads_both_values(self):
        for chosen in (True, False):
            for playing in (True, False):
                with self.subTest(chosen=chosen, playing=playing):
                    self.assertEqual(
                        self.read({
                            "settings": {"screen_off_while_playing": chosen},
                            "player_playing": playing,
                        }),
                        (chosen, playing),
                    )

    def test_a_payload_without_them_changes_nothing(self):
        self.assertEqual(self.read({"settings": {}}), self.UNCHANGED)
        self.assertEqual(self.read({}), self.UNCHANGED)

    def test_nobody_has_chosen_while_music_plays(self):
        self.assertEqual(
            self.read({"settings": {}, "player_playing": True}), (True, True)
        )

    def test_a_chosen_setting_without_the_player_holds_nothing(self):
        self.assertEqual(
            self.read({"settings": {"screen_off_while_playing": False}}),
            (False, False),
        )

    def test_only_a_boolean_is_a_choice(self):
        for value in (None, 0, "false", [], {}):
            with self.subTest(value=value):
                self.assertEqual(
                    self.read({
                        "settings": {"screen_off_while_playing": value},
                        "player_playing": "true",
                    }),
                    self.UNCHANGED,
                )

    def test_an_unusable_cache_changes_nothing(self):
        for contents in ("not json", "[]", "7", "{}",
                         '{"attributes": []}',
                         '{"attributes": {"settings": 1}}'):
            with self.subTest(contents=contents):
                self.assertEqual(self.read(contents), self.UNCHANGED)
        self.assertEqual(
            POWER_BUTTON.home_assistant_playback("/nonexistent/layout.json"),
            self.UNCHANGED,
        )


class AutoOffVerdictTest(unittest.TestCase):
    """What the inactivity timeout does once it has run out."""

    def verdict(self, idle=31.0, seconds=30, motion=None, music=None,
                off_while_playing=False):
        return POWER_BUTTON.auto_off_verdict(
            seconds, idle, motion, music, off_while_playing)

    def test_nothing_happens_before_the_timeout(self):
        self.assertIsNone(self.verdict(idle=29.9))
        self.assertIsNone(self.verdict(idle=29.9, music=0.0))

    def test_a_timeout_of_zero_never_acts(self):
        for off_while_playing in (True, False):
            self.assertIsNone(
                self.verdict(idle=9999.0, seconds=0, music=0.0,
                             off_while_playing=off_while_playing))

    def test_silence_turns_the_display_off(self):
        self.assertEqual(self.verdict(), POWER_BUTTON.AUTO_OFF)

    def test_music_holds_the_display_when_the_setting_is_off(self):
        self.assertEqual(self.verdict(idle=9999.0, music=0.0),
                         POWER_BUTTON.HOLD_MUSIC)

    def test_music_is_ignored_when_the_setting_is_on(self):
        self.assertEqual(self.verdict(music=0.0, off_while_playing=True),
                         POWER_BUTTON.AUTO_OFF)

    def test_a_gap_between_tracks_is_bridged(self):
        self.assertEqual(self.verdict(idle=600.0, music=2.0),
                         POWER_BUTTON.HOLD_MUSIC)

    def test_a_pause_gets_the_full_timeout(self):
        self.assertEqual(self.verdict(idle=600.0, music=29.9),
                         POWER_BUTTON.HOLD_MUSIC)
        self.assertEqual(self.verdict(idle=600.0, music=30.0),
                         POWER_BUTTON.AUTO_OFF)

    def test_motion_holds_whatever_the_setting_says(self):
        for off_while_playing in (True, False):
            with self.subTest(off_while_playing=off_while_playing):
                self.assertEqual(
                    self.verdict(motion=5.0,
                                 off_while_playing=off_while_playing),
                    POWER_BUTTON.HOLD_MOTION)
                self.assertEqual(
                    self.verdict(motion=30.0,
                                 off_while_playing=off_while_playing),
                    POWER_BUTTON.AUTO_OFF)

    def test_motion_during_music_does_not_change_the_reason(self):
        self.assertEqual(self.verdict(motion=1.0, music=0.0),
                         POWER_BUTTON.HOLD_MUSIC)


class StopLoop(Exception):
    """Ends the handler's endless loop at the end of a scenario."""


class Tablet:
    """The handler's main loop, on a clock and an X server that are ours.

    `idle_timer` chooses between the two ways a tablet applies the timeout:
    the handler reading the idle time through libXss, or the X server counting
    on its own.
    """

    def __init__(self, idle_timer, seconds=30, off_while_playing=True,
                 playing=False):
        self.idle_timer = idle_timer
        self.seconds = seconds
        self.playback = (off_while_playing, playing)
        self.now = 1000.0
        self.start = self.now
        self.last_input = self.now
        self.level = POWER_BUTTON.DPMS_MODE_ON
        self.stamp = 0
        self.request = (None, None)
        self.resets = []
        self.lines = []

    @property
    def lit(self):
        return self.level == POWER_BUTTON.DPMS_MODE_ON

    def set_playback(self, off_while_playing, playing):
        """What the panel caching a new payload looks like from here."""
        self.playback = (off_while_playing, playing)
        self.stamp += 1

    def ask_dark(self):
        """Somebody turns the *Screen* switch off in Home Assistant."""
        self.request = ("off", None)

    def _select(self, _readable, _writable, _failed, timeout):
        self.now += timeout
        elapsed = self.now - self.start
        while self.steps and elapsed >= self.steps[0][0]:
            self.steps.pop(0)[1](self)
        if (not self.idle_timer and self.lit and self.seconds
                and self.now - self.last_input >= self.seconds):
            self.level = POWER_BUTTON.DPMS_MODE_OFF
        if elapsed >= self.duration:
            raise StopLoop
        return [], [], []

    def _reset(self):
        self.resets.append((self.now - self.start, self.lit))
        self.last_input = self.now

    def _force(self, level):
        self.level = level

    def _request(self):
        request, self.request = self.request, (None, None)
        return request

    def run(self, duration, *steps):
        """Run the loop for some seconds, applying each step at its time."""
        self.duration = duration
        self.steps = sorted(steps, key=lambda step: step[0])
        x11 = mock.Mock()
        x11.XPending.return_value = 0
        x11.XKeysymToKeycode.return_value = 124
        x11.XGrabPointer.return_value = POWER_BUTTON.GRAB_SUCCESS
        replaced = {
            "x11": x11,
            "xext": mock.Mock(),
            "load_x_libraries": lambda: None,
            "enable_idle_detection": lambda: self.idle_timer,
            "idle_seconds": lambda: self.now - self.last_input,
            "reset_idle_timer": self._reset,
            "dpms_level": lambda: self.level,
            "force_dpms": self._force,
            "run_xset": lambda _arguments: None,
            "screen_off_seconds": lambda: self.seconds,
            "motion_wake_grace_seconds": lambda: 30,
            "home_assistant_playback": lambda: self.playback,
            "home_assistant_rotation": lambda: None,
            "configured_screen_rotation": lambda: None,
            "layout_cache_stamp": lambda: self.stamp,
            "take_display_request": self._request,
            "backlight_device": lambda: None,
            "write_display_state": lambda _on, _brightness: None,
            "log": self.lines.append,
            "signal": mock.Mock(),
            "display": None,
            "root": 0,
            "pointer_grabbed": False,
            "display_off_at": 0.0,
            "display_off_manual": True,
        }
        with mock.patch.multiple(POWER_BUTTON, **replaced), \
                mock.patch.object(POWER_BUTTON.time, "monotonic",
                                  lambda: self.now), \
                mock.patch.object(POWER_BUTTON.select, "select",
                                  self._select), \
                mock.patch.object(POWER_BUTTON.os, "pipe",
                                  return_value=(-1, -2)), \
                mock.patch.object(POWER_BUTTON.os, "set_blocking",
                                  create=True):
            try:
                POWER_BUTTON.main()
            except StopLoop:
                pass
        return self


def both_ways(test):
    """Ask one rule of both ways a tablet applies the timeout."""

    @functools.wraps(test)
    def run(self):
        for idle_timer in (True, False):
            with self.subTest(idle_timer=idle_timer):
                test(self, functools.partial(Tablet, idle_timer))

    return run


class ScreenOffWhilePlayingTest(unittest.TestCase):
    """The client rule of docs/CONTRACT.md, through the loop that applies it."""

    def held(self, tablet):
        return [line for line in tablet.lines if "postponed" in line]

    @both_ways
    def test_an_old_payload_still_turns_the_display_off(self, tablet):
        result = tablet(off_while_playing=True, playing=False).run(35)
        self.assertFalse(result.lit)
        self.assertEqual(result.resets, [])

    @both_ways
    def test_the_setting_on_turns_it_off_during_music(self, tablet):
        result = tablet(off_while_playing=True, playing=True).run(35)
        self.assertFalse(result.lit)
        self.assertEqual(result.resets, [])
        self.assertEqual(self.held(result), [])

    @both_ways
    def test_the_setting_off_keeps_it_on_during_music(self, tablet):
        result = tablet(off_while_playing=False, playing=True).run(600)
        self.assertTrue(result.lit)
        self.assertEqual(len(self.held(result)), 1)

    @both_ways
    def test_the_setting_off_changes_nothing_in_silence(self, tablet):
        result = tablet(off_while_playing=False, playing=False).run(35)
        self.assertFalse(result.lit)
        self.assertEqual(result.resets, [])

    @both_ways
    def test_a_pause_starts_the_full_timeout(self, tablet):
        pause = (100, lambda panel: panel.set_playback(False, False))
        for duration, lit in ((128, True), (135, False)):
            result = tablet(off_while_playing=False, playing=True)
            self.assertEqual(result.run(duration, pause).lit, lit)

    @both_ways
    def test_the_gap_between_two_tracks_is_not_a_pause(self, tablet):
        steps = []
        for end in range(60, 360, 60):
            steps.append((end, lambda panel: panel.set_playback(False, False)))
            steps.append((end + 4, lambda panel: panel.set_playback(False, True)))
        result = tablet(off_while_playing=False, playing=True).run(360, *steps)
        self.assertTrue(result.lit)
        # One hold, not one per track.
        self.assertEqual(len(self.held(result)), 1)

    @both_ways
    def test_turning_the_setting_on_lets_the_timeout_run(self, tablet):
        change = (100, lambda panel: panel.set_playback(True, True))
        result = tablet(off_while_playing=False, playing=True).run(135, change)
        self.assertFalse(result.lit)

    @both_ways
    def test_nothing_here_lights_a_dark_display(self, tablet):
        result = tablet(off_while_playing=True, playing=False).run(
            120,
            (10, Tablet.ask_dark),
            (20, lambda panel: panel.set_playback(False, True)),
            (30, lambda panel: panel.set_playback(True, True)),
            (40, lambda panel: panel.set_playback(False, True)),
        )
        self.assertFalse(result.lit)
        self.assertEqual(result.resets, [])

    @both_ways
    def test_a_request_turns_it_off_during_music(self, tablet):
        result = tablet(off_while_playing=False, playing=True).run(
            120, (60, Tablet.ask_dark))
        self.assertFalse(result.lit)
        self.assertTrue(all(lit for _, lit in result.resets))

    @both_ways
    def test_a_timeout_of_zero_changes_nothing(self, tablet):
        for off_while_playing in (True, False):
            result = tablet(seconds=0, playing=True,
                            off_while_playing=off_while_playing).run(600)
            self.assertTrue(result.lit)
            self.assertEqual(result.resets, [])
            self.assertEqual(self.held(result), [])


class ScreenRotationTest(unittest.TestCase):
    def read(self, settings):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "layout.json"
            path.write_text(
                json.dumps({"attributes": {"settings": settings}}),
                encoding="utf-8",
            )
            return POWER_BUTTON.home_assistant_rotation(str(path))

    def test_t560_accepts_only_half_turns(self):
        self.assertEqual(self.read({"screen_rotation": 0}), 0)
        self.assertEqual(self.read({"screen_rotation": 180}), 180)
        for angle in (90, 270, 360, "180", True):
            with self.subTest(angle=angle):
                self.assertIsNone(self.read({"screen_rotation": angle}))

    def test_missing_or_unusable_payload_has_no_rotation(self):
        self.assertIsNone(self.read({}))
        self.assertIsNone(
            POWER_BUTTON.home_assistant_rotation("/nonexistent/layout.json")
        )

    def test_half_turn_is_composed_with_existing_calibration(self):
        matrix = ["2", "0", "0.1", "0", "3", "0.2", "0", "0", "1"]
        self.assertEqual(
            POWER_BUTTON.rotated_touch_matrix(matrix, "normal", "inverted"),
            ["-2", "0", "0.9", "0", "-3", "0.8", "0", "0", "1"],
        )

    def test_second_half_turn_restores_calibration(self):
        original = ["1", "0", "0", "0", "1", "0", "0", "0", "1"]
        inverted = POWER_BUTTON.rotated_touch_matrix(
            original, "normal", "inverted"
        )
        self.assertEqual(
            POWER_BUTTON.rotated_touch_matrix(
                inverted, "inverted", "normal"
            ),
            original,
        )

    def test_unchanged_orientation_keeps_the_matrix_exactly(self):
        matrix = ["1.000", "0", "0", "0", "1.000", "0", "0", "0", "1"]
        self.assertIs(
            POWER_BUTTON.rotated_touch_matrix(matrix, "normal", "normal"),
            matrix,
        )

    def test_reads_managed_fbdev_orientation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rotation.conf"
            path.write_text(
                "# Managed by t560-set-screen-rotation.\n"
                "# T560 screen rotation: 180\n",
                encoding="utf-8",
            )
            self.assertEqual(
                POWER_BUTTON.configured_screen_rotation(str(path)), 180
            )

    def test_managed_fbdev_orientation_uses_privileged_helper(self):
        with mock.patch.object(
            POWER_BUTTON, "rotation_touchscreens", return_value=["7"]
        ), mock.patch.object(
            POWER_BUTTON, "rotation_command", return_value="button[1]=up\n"
        ), mock.patch.object(
            POWER_BUTTON, "configured_screen_rotation", return_value=0
        ), mock.patch.object(
            POWER_BUTTON, "apply_fbdev_screen_rotation", return_value=True
        ) as apply_fbdev:
            self.assertTrue(POWER_BUTTON.apply_screen_rotation(180))

        apply_fbdev.assert_called_once_with(180)

    def test_display_and_touchscreen_are_changed_together(self):
        calls = []

        def command(*arguments):
            calls.append(arguments)
            if arguments == ("xrandr", "--query"):
                return (
                    "DSI-1 connected 800x1280+0+0 "
                    "(normal left inverted right x axis y axis)\n"
                )
            if arguments[:2] == ("xinput", "query-state"):
                return "button[1]=up\n"
            if arguments[:2] == ("xinput", "list-props"):
                return (
                    "Coordinate Transformation Matrix (123): "
                    "1, 0, 0, 0, 1, 0, 0, 0, 1\n"
                )
            return ""

        with mock.patch.object(
            POWER_BUTTON, "rotation_touchscreens", return_value=["12"]
        ), mock.patch.object(
            POWER_BUTTON, "rotation_command", side_effect=command
        ):
            self.assertTrue(POWER_BUTTON.apply_screen_rotation(180))

        self.assertIn(
            ("xrandr", "--output", "DSI-1", "--rotate", "inverted"),
            calls,
        )
        self.assertIn(
            (
                "xinput", "set-prop", "12",
                "Coordinate Transformation Matrix",
                "-1", "0", "1", "0", "-1", "1", "0", "0", "1",
            ),
            calls,
        )

    def test_active_touch_defers_rotation(self):
        calls = []

        def command(*arguments):
            calls.append(arguments)
            if arguments == ("xrandr", "--query"):
                return "DSI-1 connected 800x1280+0+0 (normal left inverted right)\n"
            if arguments[:2] == ("xinput", "query-state"):
                return "button[1]=down\n"
            return ""

        with mock.patch.object(
            POWER_BUTTON, "rotation_touchscreens", return_value=["12"]
        ), mock.patch.object(
            POWER_BUTTON, "rotation_command", side_effect=command
        ):
            self.assertFalse(POWER_BUTTON.apply_screen_rotation(180))

        self.assertFalse(any(call[:2] == ("xrandr", "--output") for call in calls))


class DisplayRequestTest(unittest.TestCase):
    """What the panel asks for is read once and then forgotten, so a request
    that cannot be carried out is not retried forever."""

    def take(self, contents):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "display-request.ini"
            if contents is not None:
                path.write_text(contents, encoding="utf-8")
            original = POWER_BUTTON.DISPLAY_REQUEST
            POWER_BUTTON.DISPLAY_REQUEST = str(path)
            try:
                return POWER_BUTTON.take_display_request(), path.exists()
            finally:
                POWER_BUTTON.DISPLAY_REQUEST = original

    def test_reads_both_requests(self):
        result, remains = self.take(
            "[display]\nstate=off\nbrightness=40\n"
        )
        self.assertEqual(result, ("off", 40))
        self.assertFalse(remains)

    def test_missing_file_is_not_a_request(self):
        self.assertEqual(self.take(None), ((None, None), False))

    def test_an_unknown_state_is_ignored(self):
        result, _ = self.take("[display]\nstate=dim\n")
        self.assertEqual(result, (None, None))

    def test_an_unusable_brightness_is_ignored(self):
        result, _ = self.take("[display]\nstate=on\nbrightness=bright\n")
        self.assertEqual(result, ("on", None))


class BacklightTest(unittest.TestCase):
    """A backlight this session cannot write must read as absent, so Home
    Assistant shows the control as unavailable instead of doing nothing."""

    def device(self, directory, brightness, maximum):
        path = Path(directory) / "panel"
        path.mkdir()
        (path / "brightness").write_text(f"{brightness}\n", encoding="utf-8")
        (path / "max_brightness").write_text(f"{maximum}\n", encoding="utf-8")
        return path

    def test_percent_is_scaled_from_the_kernel_maximum(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.device(directory, 128, 255)
            self.assertEqual(
                POWER_BUTTON.read_backlight_percent(str(path)), 50
            )

    def test_no_device_reads_as_no_backlight(self):
        self.assertEqual(POWER_BUTTON.read_backlight_percent(None), -1)
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(POWER_BUTTON.backlight_device(directory))
        self.assertIsNone(POWER_BUTTON.backlight_device("/nonexistent"))

    def test_writing_never_reaches_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.device(directory, 255, 255)
            self.assertTrue(
                POWER_BUTTON.write_backlight_percent(str(path), 1)
            )
            raw = (path / "brightness").read_text(encoding="utf-8").strip()
            self.assertEqual(raw, "3")

    def test_a_maximum_of_zero_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.device(directory, 0, 0)
            self.assertFalse(
                POWER_BUTTON.write_backlight_percent(str(path), 50)
            )
            self.assertEqual(
                POWER_BUTTON.read_backlight_percent(str(path)), -1
            )


class MotionWakeGraceSecondsTest(unittest.TestCase):
    def read(self, contents):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.ini"
            path.write_text(contents, encoding="utf-8")
            return POWER_BUTTON.motion_wake_grace_seconds(str(path))

    def test_reads_the_configured_grace(self):
        self.assertEqual(self.read("[camera]\nmotion_wake_grace_seconds=45\n"),
                         45)

    def test_zero_wakes_the_display_on_the_first_motion(self):
        self.assertEqual(self.read("[camera]\nmotion_wake_grace_seconds=0\n"),
                         0)

    def test_clamps_out_of_range_values(self):
        self.assertEqual(
            self.read("[camera]\nmotion_wake_grace_seconds=-5\n"),
            POWER_BUTTON.MIN_MOTION_WAKE_GRACE_SECONDS,
        )
        self.assertEqual(
            self.read("[camera]\nmotion_wake_grace_seconds=99999\n"),
            POWER_BUTTON.MAX_MOTION_WAKE_GRACE_SECONDS,
        )

    def test_falls_back_to_the_default(self):
        self.assertEqual(
            self.read("[panel]\nscreen_off_seconds=30\n"),
            POWER_BUTTON.DEFAULT_MOTION_WAKE_GRACE_SECONDS,
        )
        self.assertEqual(
            self.read("[camera]\nmotion_wake_grace_seconds=later\n"),
            POWER_BUTTON.DEFAULT_MOTION_WAKE_GRACE_SECONDS,
        )
        self.assertEqual(
            POWER_BUTTON.motion_wake_grace_seconds("/nonexistent/config.ini"),
            POWER_BUTTON.DEFAULT_MOTION_WAKE_GRACE_SECONDS,
        )


class MotionWakeDelayTest(unittest.TestCase):
    def tearDown(self):
        POWER_BUTTON.display_off_manual = True

    def test_a_power_press_uses_the_configured_grace(self):
        POWER_BUTTON.display_off_manual = True
        self.assertEqual(POWER_BUTTON.motion_wake_delay(30), 30)

    def test_an_automatic_screen_off_only_waits_for_the_backlight(self):
        POWER_BUTTON.display_off_manual = False
        self.assertEqual(POWER_BUTTON.motion_wake_delay(30),
                         POWER_BUTTON.MOTION_SETTLE_SECONDS)


if __name__ == "__main__":
    unittest.main()
