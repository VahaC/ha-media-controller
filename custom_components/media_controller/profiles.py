"""Client profiles and room-control capability rules.

This module deliberately has no Home Assistant imports, so the capability rules
that decide which controls a client draws can be tested without a Home
Assistant runtime. See [docs/ROOM_SLOTS.md](../../../docs/ROOM_SLOTS.md).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import math
from typing import Any

CONTROL_TOGGLE = "toggle"
CONTROL_BRIGHTNESS = "brightness"
CONTROL_COLOR_TEMP = "color_temp"
# A single setpoint a card can move. Added in contract version 7 with the
# climate card; a client that does not know the name ignores it, which is
# what lets clients implement different subsets safely.
CONTROL_TARGET_TEMPERATURE = "target_temperature"
# A fan's speed, as a percentage a card can drag. It is a sweep like
# brightness, and it is added the way the cover controls were: a new value
# name in an existing list, read only by a client that knows it, so a client
# in the field is unaffected and the contract version does not move.
CONTROL_PERCENTAGE = "percentage"
# How far open something is, as a percentage a card can drag. Part of
# contract version 7 with the cover card, alongside `stop`.
CONTROL_POSITION = "position"
# Halting something that is moving. It is an action rather than a value, and
# it is the one control a blind needs that no other card type has: a blind
# takes seconds to travel and is stopped half way on purpose.
CONTROL_STOP = "stop"

# Canonical order, so that two equal control sets always compare equal.
CONTROL_ORDER = (
    CONTROL_TOGGLE,
    CONTROL_BRIGHTNESS,
    CONTROL_COLOR_TEMP,
    CONTROL_TARGET_TEMPERATURE,
    CONTROL_PERCENTAGE,
    CONTROL_POSITION,
    CONTROL_STOP,
)

# Keys of the capability mapping normalize_capabilities returns.
CAP_CONTROLS = "controls"
CAP_MIN_KELVIN = "min_kelvin"
CAP_MAX_KELVIN = "max_kelvin"
CAP_MIN_TEMP = "min_temp"
CAP_MAX_TEMP = "max_temp"
CAP_TEMP_STEP = "target_temp_step"
# The one piece of metadata a `percentage` control carries, and only when the
# fan reports a useful one. It is a whole-percent step a sweep should land
# on — a three-speed fan wants 33, not a percent at a time — and it is
# optional the way the setpoint bounds are: present only beside the control
# it belongs to, absent when the entity says nothing worth sending.
CAP_PCT_STEP = "percentage_step"

# What a target entity's state has to change for its controls to change with
# it. Nothing here may be a value that moves while the thing is simply being
# used: the brightness of a lamp and the temperature of a room both do, and
# folding one in would rebuild the payload of every panel in the house every
# time somebody dimmed a light or a room warmed up.
CAPABILITY_ATTRIBUTES = (
    "supported_color_modes",
    "brightness",
    "color_temp_kelvin",
    "min_color_temp_kelvin",
    "max_color_temp_kelvin",
    "supported_features",
    "hvac_modes",
    "min_temp",
    "max_temp",
    "target_temp_step",
    # A fan's speed step, not its current speed: it is derived from the fixed
    # number of speeds the fan has, so it is safe here. `percentage` itself
    # moves every time somebody changes the speed and must never be here.
    "percentage_step",
)
# The two of those that are read for presence rather than for their value: a
# light group reports the effective attribute without a complete
# `supported_color_modes`, so the attribute being there is the capability.
_PRESENCE_ATTRIBUTES = frozenset({"brightness", "color_temp_kelvin"})
_LIST_ATTRIBUTES = frozenset({"supported_color_modes", "hvac_modes"})

LIGHT_DOMAIN = "light"
SWITCH_DOMAIN = "switch"
CLIMATE_DOMAIN = "climate"
COVER_DOMAIN = "cover"
FAN_DOMAIN = "fan"
SENSOR_DOMAIN = "sensor"

# The domains a client can draw a control for today. A weather element and a
# sensor element are carried with an empty control list and drawn as a reading
# rather than a control — see docs/CONTRACT.md, Weather blocks and Sensor
# blocks — so both stay out of this tuple. A client ignores an element whose
# domain it cannot draw. So is a domain that is no longer a group at all.
# See docs/CONTRACT.md, Registry entries.
CARD_DOMAINS = (
    LIGHT_DOMAIN,
    SWITCH_DOMAIN,
    CLIMATE_DOMAIN,
    COVER_DOMAIN,
    FAN_DOMAIN,
)

# Every Home Assistant colour mode except these carries a brightness channel,
# so brightness is derived from the set difference rather than an allow-list
# that would need editing whenever a new colour mode is added.
MODES_WITHOUT_BRIGHTNESS = frozenset({"onoff", "unknown"})
COLOR_TEMP_MODE = "color_temp"

# Used only when a colour-temperature light does not report its own bounds.
FALLBACK_MIN_KELVIN = 2000
FALLBACK_MAX_KELVIN = 6535

# Bits of Home Assistant's `ClimateEntityFeature`, written out rather than
# imported: this module deliberately has no Home Assistant imports so that
# the rules below can be tested without a runtime. They are part of the
# public climate API and have not moved.
CLIMATE_TARGET_TEMPERATURE = 1
CLIMATE_TURN_OFF = 128
CLIMATE_TURN_ON = 256

# The mode a thermostat is in when it is off. A climate entity that lists it
# can be turned off and on again, which is what `toggle` means here.
HVAC_MODE_OFF = "off"

# Bits of Home Assistant's `CoverEntityFeature`, written out for the same
# reason as the climate ones above. They are part of the public cover API and
# have not moved.
COVER_OPEN = 1
COVER_CLOSE = 2
COVER_SET_POSITION = 4
COVER_STOP = 8

# The one bit of Home Assistant's `FanEntityFeature` this integration reads,
# written out for the same reason as the climate and cover ones above. A fan
# that sets it can be driven to any speed percentage; one that does not runs
# at a single speed. The preset-mode, oscillate and direction bits are
# deliberately not here — see `_fan_capabilities`.
FAN_SET_SPEED = 1

# Used only when a thermostat does not report its own bounds, which a real
# one always does. They are the Home Assistant defaults, and like every
# temperature in the payload they are in the unit the entity itself reports —
# the integration converts nothing and the payload names no unit.
FALLBACK_MIN_TEMP = 7.0
FALLBACK_MAX_TEMP = 35.0
FALLBACK_TEMP_STEP = 0.5


# How a stale build of one client is replaced. "Rebuild it and copy it to the
# tablet" and "flash it with ESPHome" are not the same instruction, so the
# repair issue Home Assistant shows is chosen from this rather than written
# once and made vague enough to cover both.
UPDATE_KIND_TABLET = "tablet"
UPDATE_KIND_FIRMWARE = "firmware"
# The wording for a firmware client nobody can have built themselves, so its
# issue must not send anybody to ESPHome. See `ClientProfile.issue_kind`.
ISSUE_KIND_INSTALLER = "installer"

# The boards the published firmware is built for, by the slug the release
# index, the firmware manifest and the image itself all use. A profile and a
# board are different facts: a profile is what a client can draw, and a board
# is which image it can boot.
BOARD_ESP32_S3_4848S040 = "esp32-s3-4848s040"
BOARD_WAVESHARE_43 = "waveshare-s3-touch-lcd-4.3"


@dataclass(frozen=True, slots=True)
class ClientProfile:
    """What one kind of client device can drive."""

    slug: str
    name: str
    # The layouts this client draws, in the client's own vocabulary and in the
    # order it offers them; the first is what it falls back to. The names
    # travel in `player_skin` and mean nothing outside this client, which is
    # why they live on the profile rather than in the settings record: the
    # tablet has two skins of its own and the ESP32 three of its own, and
    # neither would know what to do with the other's names. Empty for a client
    # that draws one interface.
    skins: tuple[str, ...] = ()
    # Clockwise display angles the client can apply together with touch input.
    # Empty for a source, which draws nothing.
    rotations: tuple[int, ...] = ()
    # What kind of update a stale build of this client needs; see the
    # constants above. Every panel is checked the same way — they pair, poll
    # and report alike — so this picks the wording of the repair issue, through
    # `issue_kind` below, and whether there is a firmware update entity.
    update_kind: str = UPDATE_KIND_FIRMWARE
    # Which board's published firmware this client runs, and "" for one that
    # runs none. Two boards publish the same version numbers, so this is the
    # half of an image's identity a version cannot carry: everything that
    # offers, holds or serves an image asks for it by board and version.
    board: str = ""
    # Whether somebody can have built this client from the ESPHome package.
    # Such a build carries its own Wi-Fi password and is updated the way it
    # was made, so its owner is told so; a client that exists only as a
    # published image must not be, because the instructions lead nowhere.
    esphome_package: bool = False
    # How many registry elements this client accepts in total, across every
    # group. Zero means it has no registry at all and reads `slots` instead.
    #
    # The two panels differ because the limits answer different questions: the
    # tablet's registry is read by an application with a filesystem and never
    # travels into a firmware image, while the ESP32's is held by a device
    # whose config sensor it parses with no JSON library and bounded memory.
    entity_limit: int = 0
    # Whether this client draws its player page with the `theme` block, and
    # therefore whether Home Assistant creates the twelve entities that own
    # it. False for the tablet, whose two skins carry palettes of their own
    # and which would have nothing to apply a progress-ring colour to.
    has_theme: bool = False
    # Whether this client reports the `diagnostics` block. False means the
    # diagnostic sensors are not created at all, rather than created and left
    # unavailable for the life of the installation.
    reports_diagnostics: bool = False
    # Whether the backlight has levels rather than only on and off. False
    # means there is no brightness number at all, for the same reason.
    can_dim: bool = True
    # What this client does on its own when its screen timeout runs out while
    # music plays: True turns the display off, False keeps it on. It is what
    # the *Screen off while playing* switch shows until somebody uses it, and
    # it is never sent, so changing it here changes no panel.
    screen_off_while_playing: bool = False
    # Whether this client serves the push routes, and therefore whether Home
    # Assistant watches its two states in order to post them. False for the
    # tablet, which has no such routes and never will: it is an app on a
    # device Home Assistant cannot open a socket to on demand. A client that
    # cannot be pushed to polls, and that is a complete arrangement rather
    # than a degraded one -- so nothing is created for it and nothing is
    # logged about it.
    accepts_push: bool = False
    # What this client can draw for a registry element at all, intersected
    # with what the target entity actually supports. The paired ESP32 has a
    # tap and one long-press sweep per card, which it spends on brightness for a lamp and
    # on the setpoint for a thermostat, and has nothing left to set a colour
    # temperature with — so it is told about that one and not the others.
    controls: tuple[str, ...] = CONTROL_ORDER

    @property
    def has_registry(self) -> bool:
        """Return whether this client reads a registry of room entities."""
        return self.entity_limit > 0

    @property
    def issue_kind(self) -> str:
        """Return which wording of the repair issue names this one's remedy.

        A new panel profile needs the matching
        `panel_contract_outdated_<issue_kind>` and
        `panel_never_reported_<issue_kind>` translations.
        """
        if self.update_kind == UPDATE_KIND_FIRMWARE and not self.esphome_package:
            return ISSUE_KIND_INSTALLER
        return self.update_kind

    def knows_skin(self, skin: str) -> bool:
        """Return whether this client draws the named layout."""
        return skin in self.skins


# A source is not a client device. Nothing is flashed against it, it draws
# nothing and it reads no registry; it exists because a Music Assistant player
# needs somewhere to be bound, and it owns the queue and playlist sensors a
# panel is pointed at. It carries a profile only because its config sensor is
# built by the same code every panel's is.
#
# Contract version 8 had a second thing here: `esp32_s3`, four numbered room
# slots backed by proxy entities, for a firmware that resolved entity IDs
# while compiling. That firmware needed the ESPHome integration by
# construction and is gone, and so is the profile.
SOURCE = ClientProfile(
    slug="source",
    name="Media player source",
    # Not the default vocabulary but none of it: a source has no screen, so
    # asking what it can draw a light with has no answer.
    controls=(),
)

# The tablet's two skins. "cassette" restyles the whole interface, not the
# player page alone.
SKIN_MODERN = "modern"
SKIN_CASSETTE = "cassette"

# The ESP32's three home layouts. The firmware holds the value in a select of
# its own that restores across reboots, the way `config.ini` holds the
# tablet's; these names are what the payload calls them.
SKIN_CLASSIC = "classic"
SKIN_MINIMAL_RING = "minimal_ring"
SKIN_COVER_CARD = "cover_card"

# The tablet reads a registry rather than slots, and its limit is generous:
# the payload is parsed by a GTK application with json-glib and cached to a
# file, and nothing about it is ever compiled into an image.
T560 = ClientProfile(
    slug="t560",
    rotations=(0, 180),
    name="T560 panel",
    skins=(SKIN_MODERN, SKIN_CASSETTE),
    update_kind=UPDATE_KIND_TABLET,
    entity_limit=100,
    screen_off_while_playing=True,
    controls=(
        CONTROL_TOGGLE,
        CONTROL_BRIGHTNESS,
        CONTROL_COLOR_TEMP,
        CONTROL_TARGET_TEMPERATURE,
        CONTROL_PERCENTAGE,
        CONTROL_POSITION,
        CONTROL_STOP,
    ),
)

# The ESP32-S3-4848S040 running the paired firmware. Every room card it draws
# is resolved at runtime from what Home Assistant sends it, which is what a
# registry is for. The limit is lower than the tablet's because the payload is parsed on the device itself,
# by brace depth and with no JSON library. Colour temperature is still absent:
# the firmware has buttons, and its one gesture beyond a tap is a long press
# that sweeps a value. It spends that gesture on brightness for a light and on
# the setpoint for a thermostat, and has nothing left to set a colour
# temperature with.
#
# A cover spends the same two gestures differently, which is why `position`
# and `stop` are here rather than stripped as they were until now: the long
# press is free on a blind — there is no brightness and no setpoint to sweep
# — so it sweeps the position, and the tap is free while the blind is
# travelling, because `cover.toggle` on a moving cover is not what the person
# reaching for it means. Neither costs the gesture a light or a thermostat
# already spends, which is the whole reason colour temperature still cannot
# be here.
#
# A fan is the same story as a light: a tap toggles it and the long press
# sweeps its one value, the speed percentage. `percentage` is therefore
# listed for the same reason `brightness` is, and colour temperature is still
# the odd one out because it would want a gesture this device does not have.
ESP32_S3_PANEL = ClientProfile(
    slug="esp32_s3_panel",
    rotations=(0, 90, 180, 270),
    name="ESP32-S3 panel",
    skins=(SKIN_CLASSIC, SKIN_MINIMAL_RING, SKIN_COVER_CARD),
    update_kind=UPDATE_KIND_FIRMWARE,
    board=BOARD_ESP32_S3_4848S040,
    esphome_package=True,
    entity_limit=64,
    # Both are what contract version 9 moved off the ESPHome native API and
    # into this contract. Only the ESP32 clients have either.
    has_theme=True,
    reports_diagnostics=True,
    accepts_push=True,
    controls=(
        CONTROL_TOGGLE,
        CONTROL_BRIGHTNESS,
        CONTROL_TARGET_TEMPERATURE,
        CONTROL_PERCENTAGE,
        CONTROL_POSITION,
        CONTROL_STOP,
    ),
)

# The Waveshare ESP32-S3-Touch-LCD-4.3 running the same firmware, so it draws
# the same things with the same gestures; what differs is the hardware. The
# limit is the number of cells in its room grid, 10 x 6 or 6 x 10 with the
# display turned. The backlight hangs off an I/O expander that only switches
# it. It is installed from the web installer and there is no ESPHome package
# for it.
ESP32_S3_PANEL_43 = ClientProfile(
    slug="esp32_s3_panel_43",
    rotations=ESP32_S3_PANEL.rotations,
    name='ESP32-S3 panel 4.3"',
    skins=ESP32_S3_PANEL.skins,
    update_kind=UPDATE_KIND_FIRMWARE,
    board=BOARD_WAVESHARE_43,
    entity_limit=60,
    has_theme=True,
    reports_diagnostics=True,
    can_dim=False,
    accepts_push=True,
    controls=ESP32_S3_PANEL.controls,
)

# Every client device is a panel entry with a registry, and only panels are
# offered in the panel flow. The source is in PROFILES so that a slug read
# back from storage still resolves, and out of PANEL_PROFILES because it is
# not a device anybody adds. The first panel is what an unknown slug falls
# back to, so a new one goes at the end.
PANEL_PROFILES: tuple[ClientProfile, ...] = (
    T560,
    ESP32_S3_PANEL,
    ESP32_S3_PANEL_43,
)
PROFILES: dict[str, ClientProfile] = {
    profile.slug: profile for profile in (SOURCE, *PANEL_PROFILES)
}

# Every board an image is published for, which is every section of the release
# index this integration has a use for.
FIRMWARE_BOARDS: tuple[str, ...] = tuple(
    profile.board for profile in PANEL_PROFILES if profile.board
)


def panel_profile(slug: str | None) -> ClientProfile:
    """Return a panel profile, falling back to the first one."""
    if slug and (profile := PROFILES.get(slug)) in PANEL_PROFILES:
        assert profile is not None
        return profile
    return PANEL_PROFILES[0]


# What a panel ID says about the hardware behind it. A T560 derives its own
# from a hash and writes this prefix in front of it; an ESP32 panel uses its
# MAC address and nothing else does. That makes the prefix the whole rule, and
# it only has to hold for a panel that arrived without a profile record —
# everything discovered over mDNS carries one.
#
# It cannot tell the two ESP32 boards apart, and a MAC address never will. The
# answer is the older board, and it is only ever the default of a question the
# pairing form still asks.
T560_ID_PREFIX = "t560_"


def profile_from_panel_id(panel_id: str) -> ClientProfile:
    """Return the profile a panel ID implies, for a panel that named none."""
    if panel_id.strip().lower().startswith(T560_ID_PREFIX):
        return T560
    return ESP32_S3_PANEL


def profile_for_board(board: str) -> ClientProfile | None:
    """Return the panel profile that runs a board's firmware, if one does."""
    for profile in PANEL_PROFILES:
        if board and profile.board == board:
            return profile
    return None


def order_controls(controls: Iterable[str]) -> tuple[str, ...]:
    """Return controls in canonical order, without duplicates."""
    present = set(controls)
    return tuple(control for control in CONTROL_ORDER if control in present)


def limit_controls(
    controls: Iterable[str],
    ceiling: ClientProfile | None,
) -> tuple[str, ...]:
    """Intersect what the target supports with what the client can draw.

    The ceiling is the client profile: every registry element of one client is
    drawn the same way, so there is one answer per client rather than one per
    card.
    """
    ordered = order_controls(controls)
    if ceiling is None:
        return ordered
    return tuple(control for control in ordered if control in ceiling.controls)


def normalize_capabilities(
    domain: str,
    attributes: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Convert a target entity's attributes to a plain control description.

    Clients render from the result and never parse `supported_color_modes`
    themselves; the ESP32 could not, and the panel must not duplicate the rule.

    A domain no client can draw a control for yet returns no controls at
    all, rather than a toggle nothing would render. The element still
    travels in the payload carrying its domain, so a client that learns the
    card later finds it already there. Weather and sensor keep the empty list
    even with their blocks: each block is a reading, not a control.
    """
    if domain == SWITCH_DOMAIN:
        return {CAP_CONTROLS: (CONTROL_TOGGLE,)}
    if domain == CLIMATE_DOMAIN:
        return _climate_capabilities(attributes or {})
    if domain == COVER_DOMAIN:
        return _cover_capabilities(attributes or {})
    if domain == FAN_DOMAIN:
        return _fan_capabilities(attributes or {})
    if domain != LIGHT_DOMAIN:
        return {CAP_CONTROLS: ()}

    safe_attributes = attributes or {}
    modes = safe_attributes.get("supported_color_modes") or ()
    if isinstance(modes, str):
        modes = (modes,)
    mode_set = {str(mode) for mode in modes}

    # Some light groups expose the effective state attributes without a
    # complete supported_color_modes list. Preserve their adjustment controls
    # instead of reducing an otherwise dimmable group to toggle-only.
    if "brightness" in safe_attributes and not (
        mode_set - MODES_WITHOUT_BRIGHTNESS
    ):
        mode_set.add("brightness")
    if (
        "color_temp_kelvin" in safe_attributes
        and COLOR_TEMP_MODE not in mode_set
    ):
        mode_set.add(COLOR_TEMP_MODE)

    controls = [CONTROL_TOGGLE]
    if mode_set - MODES_WITHOUT_BRIGHTNESS:
        controls.append(CONTROL_BRIGHTNESS)

    capabilities: dict[str, Any] = {}
    if COLOR_TEMP_MODE in mode_set:
        controls.append(CONTROL_COLOR_TEMP)
        capabilities[CAP_MIN_KELVIN] = _kelvin(
            safe_attributes.get("min_color_temp_kelvin"), FALLBACK_MIN_KELVIN
        )
        capabilities[CAP_MAX_KELVIN] = _kelvin(
            safe_attributes.get("max_color_temp_kelvin"), FALLBACK_MAX_KELVIN
        )

    capabilities[CAP_CONTROLS] = order_controls(controls)
    return capabilities


def _climate_capabilities(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """Convert a thermostat's attributes to the controls a card may draw.

    Two of them, and each is claimed only on evidence:

    * `toggle` needs a thermostat that can be turned off and on again. A
      climate entity says so by listing `off` among its `hvac_modes`, which
      is what Home Assistant's own `climate.turn_off` acts on; the explicit
      `TURN_ON`/`TURN_OFF` feature bits are accepted too, for an entity that
      implements them itself instead.
    * `target_temperature` needs the single-setpoint feature. An entity that
      offers only `TARGET_TEMPERATURE_RANGE` has a high and a low and no one
      number a card could move, so it is left with no setpoint control rather
      than one that would write the wrong field.
    """
    features = _integer(attributes.get("supported_features"))
    modes = attributes.get("hvac_modes") or ()
    if isinstance(modes, str):
        modes = (modes,)
    mode_set = {str(mode) for mode in modes}

    controls: list[str] = []
    if HVAC_MODE_OFF in mode_set or (
        features & CLIMATE_TURN_ON and features & CLIMATE_TURN_OFF
    ):
        controls.append(CONTROL_TOGGLE)

    capabilities: dict[str, Any] = {}
    if features & CLIMATE_TARGET_TEMPERATURE:
        controls.append(CONTROL_TARGET_TEMPERATURE)
        capabilities[CAP_MIN_TEMP] = _temperature(
            attributes.get("min_temp"), FALLBACK_MIN_TEMP
        )
        capabilities[CAP_MAX_TEMP] = _temperature(
            attributes.get("max_temp"), FALLBACK_MAX_TEMP
        )
        step = _temperature(
            attributes.get("target_temp_step"), FALLBACK_TEMP_STEP
        )
        capabilities[CAP_TEMP_STEP] = step if step > 0 else FALLBACK_TEMP_STEP
        if capabilities[CAP_MAX_TEMP] <= capabilities[CAP_MIN_TEMP]:
            # A range a card could not draw a slider over. Fall back to the
            # defaults rather than sending an inverted or empty one.
            capabilities[CAP_MIN_TEMP] = FALLBACK_MIN_TEMP
            capabilities[CAP_MAX_TEMP] = FALLBACK_MAX_TEMP

    capabilities[CAP_CONTROLS] = order_controls(controls)
    return capabilities


def _cover_capabilities(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """Convert a cover's attributes to the controls a card may draw.

    Three of them, and each on the feature bit that names it:

    * `toggle` needs **both** open and close. `cover.toggle` decides from the
      current state which of the two to call, so a blind that can only be
      opened would be given a control that works once.
    * `position` needs `SET_POSITION`, the percentage a card drags. A cover
      without it still opens and closes; it simply has no half way.
    * `stop` needs `STOP`. It is what makes a travelling blind stoppable, and
      a cover that reports no stop feature is left without the control rather
      than with a button Home Assistant would refuse.

    A cover reports no bounds: `current_position` is a percentage by
    definition, so unlike a thermostat there is nothing to send alongside.
    """
    features = _integer(attributes.get("supported_features"))

    controls: list[str] = []
    if features & COVER_OPEN and features & COVER_CLOSE:
        controls.append(CONTROL_TOGGLE)
    if features & COVER_SET_POSITION:
        controls.append(CONTROL_POSITION)
    if features & COVER_STOP:
        controls.append(CONTROL_STOP)

    return {CAP_CONTROLS: order_controls(controls)}


def _fan_capabilities(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """Convert a fan's attributes to the controls a card may draw.

    Two of them, and they are not claimed the same way:

    * `toggle` is **unconditional**. Every `fan` entity implements
      `fan.turn_on` and `fan.turn_off`, and `homeassistant.toggle` calls
      whichever the current state asks for. There is no fan that can be
      started but not stopped, the way a cover can be openable but not
      closable, so there is nothing to gate the toggle on — and a fan
      exposed as a switch until now toggled with no speed control at all,
      which is exactly the case that must keep working.
    * `percentage` needs the `SET_SPEED` feature bit. A fan without it runs
      at one speed, and a card that drew a slider would be dragging a number
      Home Assistant has nowhere to send.

    `percentage_step` is the one piece of metadata, and it is optional. A fan
    that reports a whole-percent step is one whose speeds are rungs — a
    three-speed fan reports 33 — and a sweep is nicer when it lands on them;
    a fan that reports none is swept a percent at a time, like a lamp's
    brightness. It travels only beside a `percentage` control, the way the
    setpoint bounds travel only beside `target_temperature`.

    Preset modes, oscillation and direction are deliberately not read. They
    are neither a toggle nor a single swept value, so this build has no card
    gesture for them; an entity that supports nothing else still resolves to
    a `toggle`, and one that supports them alongside a speed resolves exactly
    as if they were absent. A control name this function does not recognise
    could not reach `controls` even if it tried — `order_controls` keeps only
    the names in `CONTROL_ORDER` — so a future fan feature is ignored rather
    than mishandled.
    """
    features = _integer(attributes.get("supported_features"))

    controls: list[str] = [CONTROL_TOGGLE]
    capabilities: dict[str, Any] = {}
    if features & FAN_SET_SPEED:
        controls.append(CONTROL_PERCENTAGE)
        step = _percentage_step(attributes.get("percentage_step"))
        if step is not None:
            capabilities[CAP_PCT_STEP] = step

    capabilities[CAP_CONTROLS] = order_controls(controls)
    return capabilities


def capability_signature(attributes: Mapping[str, Any] | None) -> tuple[Any, ...]:
    """Return the state portion that can change a target's controls."""
    safe_attributes = attributes or {}
    return tuple(
        _signature_field(safe_attributes, key) for key in CAPABILITY_ATTRIBUTES
    )


def _signature_field(attributes: Mapping[str, Any], key: str) -> Any:
    """Return one attribute in the shape the signature compares it in."""
    if key in _LIST_ATTRIBUTES:
        value = attributes.get(key) or ()
        if isinstance(value, str):
            value = (value,)
        return tuple(str(item) for item in value)
    if key in _PRESENCE_ATTRIBUTES:
        return key in attributes
    return attributes.get(key)


def _kelvin(value: Any, fallback: int) -> int:
    """Read a colour-temperature bound, falling back to a usable default."""
    try:
        kelvin = int(value)
    except (TypeError, ValueError):
        return fallback
    return kelvin if kelvin > 0 else fallback


def _integer(value: Any) -> int:
    """Read a feature bitmask, treating anything unusable as no features."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(value)


def _percentage_step(value: Any) -> int | None:
    """Read a fan's speed step as a whole percent, or None when it has none.

    Home Assistant derives it from the fixed number of speeds a fan has, so a
    real one reports a number between 1 and 100. Anything else — a missing
    attribute, the string "None", a boolean, zero, a value out of range, a
    NaN — is no step at all, and a client sweeps a percent at a time instead
    of being told to snap. It is rounded to a whole percent because that is
    the resolution a speed rung is ever on, and because a step of
    33.333333 would otherwise travel into every payload and every checksum.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    step = int(round(value))
    return step if 1 <= step <= 100 else None


def _temperature(value: Any, fallback: float) -> float:
    """Read a temperature bound, falling back to a usable default.

    Rounded to one decimal because that is the resolution a thermostat is
    ever set to, and because a bound that arrives as 21.999999999 would
    otherwise travel into every payload and every checksum with it.
    """
    try:
        temperature = float(value)
    except (TypeError, ValueError):
        return fallback
    return round(temperature, 1)
