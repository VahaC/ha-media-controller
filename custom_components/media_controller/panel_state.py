"""What one panel reports, and what Home Assistant asks it to do.

This module deliberately has no Home Assistant imports, so the settings, the
command channel, and the validation of a status report can all be tested
without a Home Assistant runtime. The entities that expose them live in
`number.py`, `switch.py`, `button.py`, `sensor.py`, and `binary_sensor.py`;
the endpoint a panel reports to lives in `status.py`.

A panel polls; nothing can be pushed to it. Two ideas follow from that:

* **Settings** are a desired configuration. They travel in the config sensor
  and the panel adopts whatever it last read, so they need no acknowledgement.
* **Commands** are moments — turn the display off, restart the application.
  Each carries the millisecond timestamp at which it was issued, and a panel
  acts on one only when that timestamp is newer than the last it applied. The
  timestamp is what makes the channel safe over a poll: a command is applied
  once, a panel that was off while it was issued still sees it, and a panel
  that restarts does not replay the command that restarted it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
import time
from typing import Any
from urllib.parse import urlsplit

# Every bound below is the one the panel itself clamps to. They are repeated
# here so that a number entity cannot offer a value the tablet would silently
# refuse, which would leave Home Assistant showing something untrue.
POLL_INTERVAL_MIN_MS = 500
POLL_INTERVAL_MAX_MS = 30000
PLAYLIST_POLL_INTERVAL_MIN_MS = 10000
PLAYLIST_POLL_INTERVAL_MAX_MS = 3600000
# 0 disables the automatic screen off entirely; anything else is clamped into
# the range the button handler accepts.
SCREEN_OFF_MIN_SECONDS = 5
SCREEN_OFF_MAX_SECONDS = 3600
BRIGHTNESS_MIN = 1
BRIGHTNESS_MAX = 100

DEFAULT_POLL_INTERVAL_MS = 1000
DEFAULT_PLAYLIST_POLL_INTERVAL_MS = 60000
DEFAULT_SCREEN_OFF_SECONDS = 30

# A panel is considered present while a report arrived within this many
# seconds. It reports every minute, so two missed reports mark it offline.
REPORT_TIMEOUT_SECONDS = 180.0

# How long an over-the-air update may be under way before Home Assistant
# stops calling it "installing". It covers the whole of the slowest honest
# path: up to half a minute before the panel next reads its config sensor,
# up to five manifest attempts thirty seconds apart, downloading two
# megabytes over a tired Wi-Fi link while writing the inactive application
# slot, rebooting, reconnecting, and the first status report after that.
# Which is around five minutes at its worst, and this is that with room.
#
# It is a deadline rather than a guess in one direction: the entity says
# "installing" for the whole of it and the install service refuses a second
# press, so a panel whose update failed — the bootloader put the old image
# back, and nothing reports that it did — cannot be told to try again until
# this runs out. Once it does, the update is simply pending again, because
# the panel is on the build it was on.
UPDATE_TIMEOUT_SECONDS = 420.0

# What a firmware version may look like in a command. It is written by Home
# Assistant from the release index rather than by anybody typing, so this is
# a shape check and not a policy.
UPDATE_VERSION_MAX_LENGTH = 32

# Keys of the stored settings record and of the payload a panel reads. They
# appear in config entries on disk and in the client contract, so they may not
# be renamed casually.
SETTING_POLL_INTERVAL = "poll_interval_ms"
SETTING_PLAYLIST_POLL_INTERVAL = "playlist_poll_interval_ms"
SETTING_SCREEN_OFF = "screen_off_seconds"
SETTING_SCREEN_OFF_WHILE_PLAYING = "screen_off_while_playing"
SETTING_PLAYER_SKIN = "player_skin"
SETTING_SCREEN_ROTATION = "screen_rotation"


def _screen_rotation(value: Any) -> int | None:
    """Accept only supported integer angles; absence preserves local settings."""
    return value if type(value) is int and value in (0, 90, 180, 270) else None


def _choice(value: Any) -> bool | None:
    """Accept only a real boolean; anything else means nobody has chosen."""
    return value if isinstance(value, bool) else None


# How a client draws itself. The names are the client's own — the tablet has
# two and the ESP32 three, and neither would know what to do with the other's
# — so the vocabulary lives on the client profile and this module only checks
# the shape. An empty value means Home Assistant has not chosen: the key is
# then left out of the payload and the client keeps whatever it falls back to
# on its own, `config.ini` on the tablet and a restoring select on the ESP32.
# -------------------------------------------------------------------- theme
#
# The eight colours and four opacities a panel draws its player page with.
# Until contract version 9 these were ESPHome entities on the device's own
# ESPHome device; they are here because that is what made the ESPHome
# integration removable. The defaults are the values that firmware shipped
# with, so a panel upgraded to version 9 looks exactly as it did.
THEME_COLOR_DEFAULTS: Mapping[str, str] = {
    "color_arc": "#1a1a35",
    "color_arc_indicator": "#00cfff",
    "color_decoration": "#00cfff",
    "color_title": "#ffffff",
    "color_artist": "#5588cc",
    "color_volume": "#334466",
    "color_buttons": "#00cfff",
    "color_flat_controls": "#d8dce6",
}
THEME_OPACITY_DEFAULTS: Mapping[str, int] = {
    "opacity_album_art": 255,
    "opacity_arc": 255,
    "opacity_decoration": 153,
    "opacity_buttons": 153,
}
THEME_KEYS: tuple[str, ...] = (
    *THEME_COLOR_DEFAULTS,
    *THEME_OPACITY_DEFAULTS,
)
OPACITY_MIN = 0
OPACITY_MAX = 255
_HEX_DIGITS = frozenset("0123456789abcdef")


def _color(value: Any, fallback: str) -> str:
    """Read one colour, using the fallback for anything unusable.

    A colour is `#` and six hexadecimal digits, which is what the entity
    offers and what the contract says travels. Anything else — a name, three
    digits, an alpha channel — is a value no client could apply, so it is
    rejected here rather than sent for a device to reject.
    """
    if not isinstance(value, str):
        return fallback
    text = value.strip().lower()
    if not text.startswith("#"):
        text = f"#{text}"
    if len(text) != 7 or not set(text[1:]) <= _HEX_DIGITS:
        return fallback
    return text


def _opacity(value: Any, fallback: int) -> int:
    """Read one opacity, using the fallback for anything unusable."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    return max(OPACITY_MIN, min(int(value), OPACITY_MAX))


PLAYER_SKIN_UNSET = ""
PLAYER_SKIN_MAX_LENGTH = 32

DISPLAY_ON = "on"
DISPLAY_OFF = "off"

# The address of the layout editor a panel serves on its own hardware. It is
# reported rather than derived: the port is the client's to choose, a panel
# that has the editor switched off has no address at all, and the panel
# already knows which of its own interfaces a phone can reach it on.
#
# It is checked here rather than passed to the device registry as it arrives.
# The registry refuses a scheme it does not know by raising, so an unusable
# value would turn one malformed report into a failed report instead of an
# ignored field.
EDITOR_URL_MAX_LENGTH = 255
# Thirty-two hex characters is what the firmware mints. The ceiling is
# generous rather than exact so that a longer key from a later build is
# carried rather than silently dropped, and it is still a bound.
PUSH_KEY_MAX_LENGTH = 64
# A board is named by the slug its firmware is published under. What cannot be
# one is kept as a board nobody has, which matches no profile.
BOARD_MAX_LENGTH = 64
_BOARD_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789._-")
BOARD_UNREADABLE = "unreadable"
EDITOR_URL_SCHEMES = ("http", "https")

# The pages a panel can be sent to. They are the names the T560 application
# gives its own stack children, and a page this list does not know is refused
# here rather than sent to a client that would ignore it.
PAGE_PLAYER = "player"
PAGE_QUEUE = "queue"
PAGE_PLAYLISTS = "playlists"
PAGE_ROOM = "room"
PAGES: tuple[str, ...] = (PAGE_PLAYER, PAGE_QUEUE, PAGE_PLAYLISTS, PAGE_ROOM)

# Bounds a reported diagnostic has to fall inside to be believed. Both are
# generous: they exist to reject a parse that went wrong on the tablet, not to
# judge the reading.
WIFI_MIN_DBM = -120
WIFI_MAX_DBM = 0
TEMPERATURE_MIN_C = -50.0
TEMPERATURE_MAX_C = 150.0

# Bounds for the optional diagnostics block. They exist to reject nonsense
# rather than to describe the hardware: an ESP32-S3 with octal PSRAM cannot
# have 32 MiB of heap free, and a report that says so is a broken client, not
# a discovery. A value outside its range is read as "not reported".
HEAP_MAX_BYTES = 33554432
PSRAM_MAX_BYTES = 67108864
FRAGMENTATION_MIN = 0.0
FRAGMENTATION_MAX = 100.0
LOOP_TIME_MAX_MS = 60000.0
# A refresh rate no display a client of this integration drives can exceed,
# a count of restarts no window can honestly hold, and a frame late by more
# than a second. All three are sanity ceilings rather than expectations: past
# them the client is broken and the reading is not a discovery.
DISPLAY_FPS_MAX = 240.0
DISPLAY_DESYNCS_MAX = 100000.0
DISPLAY_FLUSHES_MAX = 1000000.0
DISPLAY_JITTER_MAX_US = 1000000.0
RESET_REASON_MAX_LENGTH = 64

# An uptime is republished only when the start time it implies moves by more
# than this. Every report would otherwise shift it by a second or two, purely
# from rounding and network delay, and the sensor would never sit still.
UPTIME_TOLERANCE_SECONDS = 15.0


def _clamp(value: Any, minimum: int, maximum: int, fallback: int) -> int:
    """Return an integer inside the bounds, or the fallback when unusable."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(minimum, min(number, maximum))


def _percent(value: Any) -> int:
    """Read a reported percentage, using -1 for a value that is not one."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return -1
    return number if 0 <= number <= 100 else -1


def _player_skin(value: Any) -> str:
    """Read the requested skin, checking its shape and not its meaning.

    Which names are real is the client profile's business; the select entity
    offers only what its own client draws. Anything that could not be a layout
    name at all is dropped here so that a hand-edited config entry cannot put
    nonsense into the payload every client then has to defend against.
    """
    if not isinstance(value, str):
        return PLAYER_SKIN_UNSET
    skin = value.strip().lower()
    if not skin or len(skin) > PLAYER_SKIN_MAX_LENGTH:
        return PLAYER_SKIN_UNSET
    if not all(character.isalnum() or character in "_-" for character in skin):
        return PLAYER_SKIN_UNSET
    return skin


def _push_key(value: Any) -> str:
    """Read the key a panel wants on a push, using "" for none.

    The panel mints it, keeps it in flash and repeats it in every report, so
    what arrives here is hex from its own generator. Only the shape is
    checked, and narrowly: this value is written into an outgoing request
    header, and a header is not a place a stray newline may reach.
    """
    if not isinstance(value, str):
        return ""
    key = value.strip()
    if not key or len(key) > PUSH_KEY_MAX_LENGTH:
        return ""
    if not all(character in "0123456789abcdefABCDEF" for character in key):
        return ""
    return key


def _board(value: Any) -> str:
    """Read which board a panel runs on, using "" for one that did not say.

    Not saying has a meaning, so it is kept apart from saying something
    unusable: an older 480x480 panel is silent and is given firmware, and a
    report nobody can read must not pass for one. The shape is narrow because
    the name is shown to a person in a repair issue.
    """
    if value is None or value == "":
        return ""
    if (
        not isinstance(value, str)
        or len(value) > BOARD_MAX_LENGTH
        or not set(value) <= _BOARD_CHARACTERS
    ):
        return BOARD_UNREADABLE
    return value


def _editor_url(value: Any) -> str:
    """Read the editor address a panel serves, using "" for none.

    Only the shape is checked, and deliberately narrowly: an ordinary
    `http` or `https` address of a host, with nothing in front of it. A panel
    reports where its own editor answers, and that is the whole of what this
    field may become — anything else would be a link Home Assistant offers to
    click on the strength of one HTTP request.
    """
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if not url or len(url) > EDITOR_URL_MAX_LENGTH:
        return ""
    if any(character.isspace() for character in url):
        return ""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    if parsed.scheme not in EDITOR_URL_SCHEMES or not parsed.hostname:
        return ""
    # Credentials in the address would be stored in the device registry and
    # shown to anybody who opens the device page.
    if "@" in parsed.netloc:
        return ""
    return url


def _flag(value: Any) -> bool:
    """Read a reported boolean without trusting its type."""
    return value is True


def _contract_version(value: Any) -> int:
    """Read the contract version a client claims, using 0 for none.

    What the number means — which version is current, and what an older one
    should lead to — belongs to `contract.py`. All that happens here is
    reading it out of a report that cannot be trusted to carry one: a panel
    built before the field existed sends nothing at all.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    number = int(value)
    return number if number > 0 else 0


def _reset_reason(value: Any) -> str:
    """Read why a client last restarted, or "" when it did not say.

    It becomes the state of a text sensor, so it is bounded: a Home Assistant
    state is limited to 255 characters, and nothing a client has to say about
    a reset needs more than a short phrase.
    """
    if not isinstance(value, str):
        return ""
    return value.strip()[:RESET_REASON_MAX_LENGTH]


def _bounded(value: Any, minimum: float, maximum: float) -> float | None:
    """Read a reported measurement, using None for one that is not usable."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if minimum <= value <= maximum else None


def now_ms() -> int:
    """Return the timestamp a command is issued at."""
    return int(time.time() * 1000)


def _subscribe(
    listeners: list[Callable[[], None]],
    listener: Callable[[], None],
) -> Callable[[], None]:
    """Add a listener and return the function that removes it again."""
    listeners.append(listener)

    def remove() -> None:
        if listener in listeners:
            listeners.remove(listener)

    return remove


@dataclass(frozen=True, slots=True)
class PanelSettings:
    """The tablet-local settings Home Assistant owns.

    They used to live in `config.ini` on the tablet, which meant editing a
    file over SSH. The file still holds them, as the fallback a panel starts
    from before it has read Home Assistant even once.
    """

    poll_interval_ms: int = DEFAULT_POLL_INTERVAL_MS
    playlist_poll_interval_ms: int = DEFAULT_PLAYLIST_POLL_INTERVAL_MS
    screen_off_seconds: int = DEFAULT_SCREEN_OFF_SECONDS
    player_skin: str = PLAYER_SKIN_UNSET
    screen_rotation: int | None = None
    # Whether that timeout also runs while music plays. None until somebody
    # chooses, because the clients differ in what they do on their own; see
    # `ClientProfile.screen_off_while_playing`.
    screen_off_while_playing: bool | None = None

    @classmethod
    def from_stored(cls, stored: Mapping[str, Any] | None) -> PanelSettings:
        """Read the settings of a config entry, repairing bad values."""
        source = stored or {}
        return cls(
            poll_interval_ms=_clamp(
                source.get(SETTING_POLL_INTERVAL),
                POLL_INTERVAL_MIN_MS,
                POLL_INTERVAL_MAX_MS,
                DEFAULT_POLL_INTERVAL_MS,
            ),
            playlist_poll_interval_ms=_clamp(
                source.get(SETTING_PLAYLIST_POLL_INTERVAL),
                PLAYLIST_POLL_INTERVAL_MIN_MS,
                PLAYLIST_POLL_INTERVAL_MAX_MS,
                DEFAULT_PLAYLIST_POLL_INTERVAL_MS,
            ),
            screen_off_seconds=_screen_off(source.get(SETTING_SCREEN_OFF)),
            player_skin=_player_skin(source.get(SETTING_PLAYER_SKIN)),
            screen_rotation=_screen_rotation(source.get(SETTING_SCREEN_ROTATION)),
            screen_off_while_playing=_choice(
                source.get(SETTING_SCREEN_OFF_WHILE_PLAYING)
            ),
        )

    def with_value(self, key: str, value: Any) -> PanelSettings:
        """Return these settings with one key replaced and re-validated."""
        stored = dict(self.as_stored())
        stored[key] = value
        return PanelSettings.from_stored(stored)

    def as_stored(self) -> dict[str, Any]:
        """Return the config-entry representation of these settings."""
        return {
            SETTING_POLL_INTERVAL: self.poll_interval_ms,
            SETTING_PLAYLIST_POLL_INTERVAL: self.playlist_poll_interval_ms,
            SETTING_SCREEN_OFF: self.screen_off_seconds,
            SETTING_PLAYER_SKIN: self.player_skin,
            SETTING_SCREEN_ROTATION: self.screen_rotation,
            SETTING_SCREEN_OFF_WHILE_PLAYING: self.screen_off_while_playing,
        }

    def as_payload(self) -> dict[str, Any]:
        """Return what a panel reads from its config sensor.

        A skin nobody has chosen is left out rather than sent as an empty
        string, so a client that has never been configured keeps its own
        fallback instead of being handed a name it would have to reject.
        """
        payload = self.as_stored()
        if self.screen_rotation is None:
            payload.pop(SETTING_SCREEN_ROTATION, None)
        if self.screen_off_while_playing is None:
            payload.pop(SETTING_SCREEN_OFF_WHILE_PLAYING, None)
        if not self.player_skin:
            payload.pop(SETTING_PLAYER_SKIN, None)
        return payload


@dataclass(frozen=True, slots=True)
class PanelTheme:
    """How one panel colours its player page.

    Home Assistant owns every value, the way it owns the settings above, and a
    panel keeps what it applied in its own flash so that it comes back looking
    the same after a reboot with Home Assistant down.

    Field names are the payload keys and the entity keys, deliberately: an
    entity reads its own value with `getattr(theme, self._theme_key)`, and a
    thirteenth colour is then one entry in the defaults above and one line
    here rather than a mapping to keep in step.
    """

    color_arc: str = THEME_COLOR_DEFAULTS["color_arc"]
    color_arc_indicator: str = THEME_COLOR_DEFAULTS["color_arc_indicator"]
    color_decoration: str = THEME_COLOR_DEFAULTS["color_decoration"]
    color_title: str = THEME_COLOR_DEFAULTS["color_title"]
    color_artist: str = THEME_COLOR_DEFAULTS["color_artist"]
    color_volume: str = THEME_COLOR_DEFAULTS["color_volume"]
    color_buttons: str = THEME_COLOR_DEFAULTS["color_buttons"]
    color_flat_controls: str = THEME_COLOR_DEFAULTS["color_flat_controls"]
    opacity_album_art: int = THEME_OPACITY_DEFAULTS["opacity_album_art"]
    opacity_arc: int = THEME_OPACITY_DEFAULTS["opacity_arc"]
    opacity_decoration: int = THEME_OPACITY_DEFAULTS["opacity_decoration"]
    opacity_buttons: int = THEME_OPACITY_DEFAULTS["opacity_buttons"]

    @classmethod
    def from_stored(cls, stored: Mapping[str, Any] | None) -> PanelTheme:
        """Read a stored theme, repairing every value that is unusable."""
        source = stored or {}
        values: dict[str, Any] = {
            key: _color(source.get(key), fallback)
            for key, fallback in THEME_COLOR_DEFAULTS.items()
        }
        values.update(
            {
                key: _opacity(source.get(key), fallback)
                for key, fallback in THEME_OPACITY_DEFAULTS.items()
            }
        )
        return cls(**values)

    def with_value(self, key: str, value: Any) -> PanelTheme:
        """Return this theme with one key replaced and re-validated."""
        stored = dict(self.as_stored())
        stored[key] = value
        return PanelTheme.from_stored(stored)

    def as_stored(self) -> dict[str, Any]:
        """Return the config-entry representation of this theme."""
        return {key: getattr(self, key) for key in THEME_KEYS}

    def as_payload(self) -> dict[str, Any]:
        """Return what a panel reads from its config sensor.

        Every key is always present. Unlike `player_skin`, there is no such
        thing as "nobody has chosen": a colour always has a value, and the
        defaults above are the ones the firmware itself shipped with.
        """
        return self.as_stored()


def _screen_off(value: Any) -> int:
    """Read the screen-off timeout, where 0 means never."""
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        return DEFAULT_SCREEN_OFF_SECONDS
    if seconds <= 0:
        return 0
    return max(SCREEN_OFF_MIN_SECONDS, min(seconds, SCREEN_OFF_MAX_SECONDS))


@dataclass(frozen=True, slots=True)
class PanelCommands:
    """The moments a panel has been asked to act on.

    Every timestamp is milliseconds since the epoch. A zero means the command
    has never been issued in this Home Assistant run, and the panel then has
    nothing to compare against and does nothing.
    """

    display_state: str = ""
    display_at: int = 0
    brightness: int = 0
    brightness_at: int = 0
    restart_at: int = 0
    page: str = ""
    page_at: int = 0
    # The build a panel has been asked to install over the air. It names the
    # version and nothing else: where the image is, and the permission to
    # fetch it, are answered by the firmware endpoint the panel then calls
    # with its own token. Attributes of a config sensor are readable by every
    # account in the installation, so a download nonce has no business here.
    update_version: str = ""
    update_at: int = 0

    def as_payload(self) -> dict[str, Any]:
        """Return the command block of the config sensor.

        A command that was never issued is omitted rather than sent as a zero,
        so the attribute stays empty on a panel nobody has touched.
        """
        payload: dict[str, Any] = {}
        if self.display_at:
            payload["display"] = {
                "state": self.display_state,
                "at": self.display_at,
            }
        if self.brightness_at:
            payload["brightness"] = {
                "value": self.brightness,
                "at": self.brightness_at,
            }
        if self.restart_at:
            payload["restart"] = {"at": self.restart_at}
        if self.page_at:
            payload["page"] = {"value": self.page, "at": self.page_at}
        if self.update_at:
            payload["update"] = {
                "version": self.update_version,
                "at": self.update_at,
            }
        return payload


@dataclass(frozen=True, slots=True)
class PanelStatus:
    """The last report one panel sent about itself.

    Every field has a value that means "not reported": -1 for a percentage,
    False for a flag. A panel that has never reported is simply all of them,
    which is what makes the entities unavailable rather than wrong.
    """

    battery_percent: int = -1
    battery_charging: bool = False
    display_on: bool = False
    display_known: bool = False
    brightness: int = -1
    app_version: str = ""
    # Where the editor this panel serves answers, and "" for a panel that
    # serves none. It becomes the link on the panel's device page.
    editor_url: str = ""
    # What this panel wants on the `X-Panel-Push-Key` header of a push, and
    # "" for a panel that accepts none -- an older build, or one that is no
    # longer paired. It is the whole of what decides whether this integration
    # pushes to a panel or leaves it polling, so it is never assumed and only
    # ever read from a report.
    push_key: str = ""
    # Whether the report carried the field at all, which is a different
    # question from whether it carried a key. Absent means a build from
    # before the push routes; present and empty means a build that has them
    # and has no key to offer, which is a fault on the device rather than a
    # missing feature. The panel has no readable log, so this distinction is
    # the only way to tell those two apart from here.
    push_key_reported: bool = False
    # Which board the firmware says it runs on, and "" for a panel that does
    # not say. It is compared with the panel's profile and picks nothing by
    # itself; see `board_matches` in `firmware_release.py`.
    board: str = ""
    # The protocol the client says it speaks, and 0 for one that says
    # nothing. `app_version` is a release number and answers a different
    # question: it says when this build shipped, not what it understands.
    contract_version: int = 0
    page: str = ""
    uptime_seconds: float | None = None
    wifi_dbm: float | None = None
    temperature_c: float | None = None
    # The optional diagnostics block, added in contract version 9. None is
    # "not reported", which is what keeps the sensor unavailable rather than
    # claiming zero bytes free. Only a client whose profile says it reports
    # them gets the entities at all.
    heap_free: float | None = None
    heap_max_block: float | None = None
    heap_min_free: float | None = None
    heap_fragmentation: float | None = None
    psram_free: float | None = None
    loop_time: float | None = None
    # The longest single HTTP exchange the client measured since its last
    # report. It answers what `loop_time` cannot: a long loop says something
    # blocked, this says whether the something was the network.
    http_ms: float | None = None
    # The longest single application of a payload: the parse, the sensor
    # updates it publishes and the widget writes those fire. Read beside
    # `http_ms` -- together they say which half of a poll cycle is expensive,
    # and what `loop_time` has left over after both is the drawing itself.
    parse_ms: float | None = None
    # What the client's own display did over the same window. Only a client
    # that refreshes its screen out of its own memory reports these; one whose
    # panel is driven by hardware it does not manage has nothing to say and
    # sends none of the three.
    #
    # `display_desyncs` is the reading with a person behind it: every count is
    # a frame whose transfer had to be restarted, which is the picture jumping
    # and settling. The other two are what it is measured against -- the rate
    # the display actually ran at, and how close the frames that survived came
    # to the same fate.
    display_fps: float | None = None
    display_desyncs: float | None = None
    # Regions the client copied into its display over the window. The
    # denominator for `display_desyncs`: desyncs in a window that had no
    # flushes in it did not come from anything the client drew.
    display_flushes: float | None = None
    display_jitter_us: float | None = None
    reset_reason: str = ""

    @property
    def names_a_build(self) -> bool:
        """Return whether the panel has said anything about its firmware.

        Until it has, a board it did not name is not an answer either.
        """
        return bool(self.board or self.app_version)

    @classmethod
    def from_report(cls, report: Mapping[str, Any]) -> PanelStatus:
        """Read one status report, ignoring anything malformed.

        The report comes from the tablet over HTTP. It is validated here
        rather than trusted, so a panel running an older or a broken build
        cannot put a nonsense value into a Home Assistant sensor.
        """
        battery = report.get("battery")
        battery = battery if isinstance(battery, Mapping) else {}
        display = report.get("display")
        display = display if isinstance(display, Mapping) else {}

        percent = _percent(battery.get("percent"))
        if not _flag(battery.get("available")):
            percent = -1

        diagnostics = report.get("diagnostics")
        diagnostics = diagnostics if isinstance(diagnostics, Mapping) else {}

        page = str(report.get("page") or "")
        uptime = report.get("uptime_seconds")
        if isinstance(uptime, bool) or not isinstance(uptime, (int, float)):
            uptime = None
        elif uptime < 0:
            uptime = None

        return cls(
            battery_percent=percent,
            battery_charging=percent >= 0 and _flag(battery.get("charging")),
            display_on=_flag(display.get("on")),
            display_known=_flag(display.get("available")),
            brightness=_percent(display.get("brightness")),
            app_version=str(report.get("version") or "")[:32],
            editor_url=_editor_url(report.get("editor_url")),
            push_key=_push_key(report.get("push_key")),
            push_key_reported=isinstance(report.get("push_key"), str),
            board=_board(report.get("board")),
            contract_version=_contract_version(report.get("contract_version")),
            page=page if page in PAGES else "",
            uptime_seconds=None if uptime is None else float(uptime),
            wifi_dbm=_bounded(report.get("wifi_dbm"), WIFI_MIN_DBM,
                              WIFI_MAX_DBM),
            temperature_c=_bounded(report.get("temperature_c"),
                                   TEMPERATURE_MIN_C, TEMPERATURE_MAX_C),
            heap_free=_bounded(diagnostics.get("heap_free"), 0,
                               HEAP_MAX_BYTES),
            heap_max_block=_bounded(diagnostics.get("heap_max_block"), 0,
                                    HEAP_MAX_BYTES),
            heap_min_free=_bounded(diagnostics.get("heap_min_free"), 0,
                                   HEAP_MAX_BYTES),
            heap_fragmentation=_bounded(
                diagnostics.get("heap_fragmentation"),
                FRAGMENTATION_MIN,
                FRAGMENTATION_MAX,
            ),
            psram_free=_bounded(diagnostics.get("psram_free"), 0,
                                PSRAM_MAX_BYTES),
            loop_time=_bounded(diagnostics.get("loop_time"), 0,
                               LOOP_TIME_MAX_MS),
            http_ms=_bounded(diagnostics.get("http_ms"), 0,
                             LOOP_TIME_MAX_MS),
            parse_ms=_bounded(diagnostics.get("parse_ms"), 0,
                              LOOP_TIME_MAX_MS),
            display_fps=_bounded(diagnostics.get("display_fps"), 0,
                                 DISPLAY_FPS_MAX),
            display_desyncs=_bounded(diagnostics.get("display_desyncs"), 0,
                                     DISPLAY_DESYNCS_MAX),
            display_flushes=_bounded(diagnostics.get("display_flushes"), 0,
                                     DISPLAY_FLUSHES_MAX),
            display_jitter_us=_bounded(diagnostics.get("display_jitter_us"), 0,
                                       DISPLAY_JITTER_MAX_US),
            reset_reason=_reset_reason(diagnostics.get("reset_reason")),
        )


class PanelState:
    """Everything Home Assistant knows and asks about one panel.

    The entities, the config sensor, and the status endpoint all read and
    write through this object; none of them talks to another directly. It is
    deliberately free of Home Assistant types so that the rules above can be
    tested on their own.
    """

    def __init__(
        self,
        settings: PanelSettings | None = None,
        theme: PanelTheme | None = None,
    ) -> None:
        """Initialize with the settings stored on the config entry."""
        self.settings = settings or PanelSettings()
        self.theme = theme or PanelTheme()
        self.commands = PanelCommands()
        self.status = PanelStatus()
        # Monotonic, for deciding whether the panel is still present.
        self.reported_at: float | None = None
        # Wall-clock seconds; the two timestamp sensors need a real date, not
        # a monotonic one.
        self.reported_wall_at: float | None = None
        self.started_at: float | None = None
        # The firmware version an update was asked for, and when. Both are
        # cleared the moment the panel reports that version; see
        # `update_in_progress`.
        self.update_requested: str = ""
        self.update_requested_at: float | None = None
        self._listeners: list[Callable[[], None]] = []
        self._config_listeners: list[Callable[[], None]] = []

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Subscribe to any change; returns the function that unsubscribes."""
        return _subscribe(self._listeners, listener)

    def add_config_listener(
        self,
        listener: Callable[[], None],
    ) -> Callable[[], None]:
        """Subscribe to the part of this state a panel actually reads.

        The config sensor uses this rather than `add_listener`. A report from
        the tablet, or the timer that decides whether the last one is still
        recent, changes nothing the panel needs to be told, and re-writing an
        identical payload every half minute would put a state change in the
        event bus for nothing.
        """
        return _subscribe(self._config_listeners, listener)

    def notify(self) -> None:
        """Tell every entity to re-read this state.

        Called on its own by the presence timer: nothing here changed, but
        whether the last report is still recent enough to believe did.
        """
        for listener in list(self._listeners):
            listener()

    def _notify_configuration(self) -> None:
        """Tell the entities and the panel that its configuration moved."""
        self.notify()
        for listener in list(self._config_listeners):
            listener()

    # ------------------------------------------------------------- settings

    def set_setting(self, key: str, value: Any) -> PanelSettings:
        """Change one setting and return the new set, for storing."""
        updated = self.settings.with_value(key, value)
        if updated != self.settings:
            self.settings = updated
            self._notify_configuration()
        return self.settings

    # ---------------------------------------------------------------- theme

    def set_theme_value(self, key: str, value: Any) -> PanelTheme:
        """Change one theme value and return the new theme, for storing."""
        updated = self.theme.with_value(key, value)
        if updated != self.theme:
            self.theme = updated
            self._notify_configuration()
        return self.theme

    # ------------------------------------------------------------- commands

    def request_display(self, on: bool, *, at: int | None = None) -> None:
        """Ask the panel to turn its display on or off."""
        self.commands = replace(
            self.commands,
            display_state=DISPLAY_ON if on else DISPLAY_OFF,
            display_at=now_ms() if at is None else at,
        )
        # The switch reports what the panel last confirmed, so the optimistic
        # value is recorded here too; the next report overrules it.
        self.status = replace(self.status, display_on=on, display_known=True)
        self._notify_configuration()

    def request_brightness(self, percent: int, *, at: int | None = None) -> None:
        """Ask the panel to set its backlight brightness."""
        value = _clamp(percent, BRIGHTNESS_MIN, BRIGHTNESS_MAX, BRIGHTNESS_MAX)
        self.commands = replace(
            self.commands,
            brightness=value,
            brightness_at=now_ms() if at is None else at,
        )
        self.status = replace(self.status, brightness=value)
        self._notify_configuration()

    def request_restart(self, *, at: int | None = None) -> None:
        """Ask the panel to restart its application."""
        self.commands = replace(
            self.commands, restart_at=now_ms() if at is None else at
        )
        self._notify_configuration()

    def request_update(
        self,
        version: str,
        *,
        at: int | None = None,
        now: float | None = None,
    ) -> bool:
        """Ask the panel to install one build over the air.

        Returns whether the request was made. Nothing is pushed: the version
        travels in the config sensor like every other command, and the panel
        acts on it once, the first time it reads an `at` newer than the one
        it last acted on.

        Home Assistant also remembers that it asked, because an update is the
        one command whose completion is observable — the panel comes back
        reporting a different version — and the update entity has to be able
        to say "installing" until it does.
        """
        name = version.strip()
        if not name or len(name) > UPDATE_VERSION_MAX_LENGTH:
            return False
        self.commands = replace(
            self.commands,
            update_version=name,
            update_at=now_ms() if at is None else at,
        )
        self.update_requested = name
        self.update_requested_at = (
            time.monotonic() if now is None else now
        )
        self._notify_configuration()
        return True

    def update_in_progress(self, *, now: float | None = None) -> bool:
        """Return whether an update asked for is still plausibly happening.

        A panel cannot report progress: ESPHome's HTTP update writes the
        flash from the main loop and the device answers nothing at all while
        it does. So this is a window rather than a measurement — it closes
        when the panel reports the version that was asked for, and it closes
        on its own when the window runs out.
        """
        if not self.update_requested or self.update_requested_at is None:
            return False
        current = time.monotonic() if now is None else now
        return current - self.update_requested_at < UPDATE_TIMEOUT_SECONDS

    def request_page(self, page: str, *, at: int | None = None) -> bool:
        """Ask the panel to show one of its pages.

        Returns whether the page is one a client knows. An unknown name is
        refused here rather than sent, because a client that does not
        recognise it would silently do nothing and the select entity would
        then show a page the tablet is not on.
        """
        if page not in PAGES:
            return False
        self.commands = replace(
            self.commands, page=page, page_at=now_ms() if at is None else at
        )
        self.status = replace(self.status, page=page)
        self._notify_configuration()
        return True

    # --------------------------------------------------------------- status

    def apply_report(
        self,
        report: Mapping[str, Any],
        *,
        now: float | None = None,
        wall: float | None = None,
    ) -> None:
        """Record what a panel just said about itself."""
        self.status = PanelStatus.from_report(report)
        self.reported_at = time.monotonic() if now is None else now
        self.reported_wall_at = time.time() if wall is None else wall
        self._record_started_at(
            self.status.uptime_seconds, self.reported_wall_at
        )
        # A panel that comes back naming the build it was asked to install
        # has finished. Nothing else can tell Home Assistant that: the device
        # is unreachable for the whole of an update and says nothing about it
        # afterwards either.
        if (
            self.update_requested
            and self.status.app_version == self.update_requested
        ):
            self.update_requested = ""
            self.update_requested_at = None
            # And the command itself stops being sent. The panel keeps the
            # watermark, so a later request with a newer `at` still reaches
            # it; what goes away is a block that would otherwise sit in the
            # config sensor for the life of the entry, telling the firmware
            # endpoint that a build the panel is already running is waiting
            # for it.
            self.commands = replace(
                self.commands, update_version="", update_at=0
            )
        self.notify()

    def is_online(self, *, now: float | None = None) -> bool:
        """Return whether a report arrived recently enough to be believed."""
        if self.reported_at is None:
            return False
        current = time.monotonic() if now is None else now
        return current - self.reported_at < REPORT_TIMEOUT_SECONDS

    def _record_started_at(self, uptime: float | None, wall: float) -> None:
        """Remember when the panel application started.

        The tablet reports how long it has been running, and the interesting
        fact is the moment it started: that stays still while the application
        does, and moving means it restarted. Every report would shift it by a
        second or two through rounding and network delay, so a small drift is
        treated as the same start.
        """
        if uptime is None:
            self.started_at = None
            return
        started_at = wall - uptime
        if (
            self.started_at is None
            or abs(started_at - self.started_at) > UPTIME_TOLERANCE_SECONDS
        ):
            self.started_at = started_at

    # -------------------------------------------------------------- payload

    def as_payload(self) -> dict[str, Any]:
        """Return the settings, theme and commands of the config sensor."""
        return {
            "settings": self.settings.as_payload(),
            "theme": self.theme.as_payload(),
            "commands": self.commands.as_payload(),
        }
