"""Telling a person that one half of the contract is behind the other.

The integration and the panel are released separately, so one of them can be
older than the other and both directions fail quietly. An old panel never
calls the status endpoint and never reads `settings` or `commands`, which
leaves Battery, Screen, Page and the rest sitting unavailable with nothing to
explain them. This module turns that into a repair issue that names the panel
and says what to do about it.

Every panel is checked the same way, because every panel behaves the same
way: the tablet and the paired ESP32 firmware both pair, both poll the config
sensor and both report. Only the remedy differs — a tablet is rebuilt and
copied over SSH, an ESP32 is reflashed, and not every ESP32 board could have
been built with ESPHome — so the profile picks the wording of the issue and
nothing else.

The other direction — a new panel against an old integration — cannot be
reported here at all, because an old integration is by definition a build
without this file in it. Each panel notices that one itself and says so where
its own user looks: the tablet on its status line, in `update_config` in
`clients/t560/src/application.c`, and the ESP32 panel in its serial log,
in `ui_load_room_config` in `firmware/media-controller-paired.yaml`.

A second issue is about the panel and not about its age: an ESP32 panel that
was added as the wrong device type. It is given no firmware until that is put
right, because an image for another board installs and leaves a black screen,
and nothing else in Home Assistant would say why.

The rules being applied live in `contract.py` and `firmware_release.py`, which
have no Home Assistant imports and are tested on their own. Everything here is
the Home Assistant half: reading the evidence out of the registries and writing
the issue.
"""

from __future__ import annotations

import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, issue_registry as ir

from .const import CONF_PROFILE, DOMAIN, INSTALLER_URL
from .contract import (
    CONTRACT_VERSION,
    PANEL_CONTRACT_OK,
    PANEL_CONTRACT_OUTDATED,
    panel_contract_verdict,
)
from .firmware_release import TOP_LEVEL_BOARD, board_matches
from .panel_state import PanelState
from .profiles import (
    UPDATE_KIND_FIRMWARE,
    UPDATE_KIND_TABLET,
    ClientProfile,
    panel_profile,
    profile_for_board,
)

# Where each update procedure is written down. The issue text names the step;
# these are for the reader who wants the whole thing.
REPOSITORY_URL = "https://github.com/VahaC/ha-media-controller/blob/main"
DOCUMENTATION_URL = {
    UPDATE_KIND_TABLET: (
        f"{REPOSITORY_URL}/clients/t560/docs/BUILD_AND_INSTALL.md"
    ),
    UPDATE_KIND_FIRMWARE: (
        f"{REPOSITORY_URL}/docs/ESP32_PAIRED_CONTROLLER.md"
    ),
}

# One issue per case per kind of client. The two cases are the same defect
# with different evidence, and the two kinds need different instructions.
ISSUE_PANEL_OUTDATED = "panel_contract_outdated"
ISSUE_PANEL_SILENT = "panel_never_reported"

# A panel that is not on the board it was added as. The last two are the same
# defect where the first wording would be untrue: a panel that names no board
# at all, and one that names a board this integration has no type for.
ISSUE_WRONG_BOARD = "panel_wrong_board"
ISSUE_WRONG_BOARD_SILENT = "panel_wrong_board_not_named"
ISSUE_WRONG_BOARD_UNKNOWN = "panel_wrong_board_unknown"
WRONG_BOARD_URL = (
    f"{DOCUMENTATION_URL[UPDATE_KIND_FIRMWARE]}"
    "#a-panel-added-as-the-wrong-device-type"
)


@callback
def async_panel_issue_id(entry: ConfigEntry) -> str:
    """Return the ID of the issue about one panel's build."""
    return f"panel_contract_{entry.entry_id}"


@callback
def async_board_issue_id(entry: ConfigEntry) -> str:
    """Return the ID of the issue about one panel's device type.

    Its own rather than the one above, because Home Assistant remembers an
    ignored issue by its ID and ignoring one must not hide the other.
    """
    return f"panel_board_{entry.entry_id}"


@callback
def _async_update_board_issue(
    hass: HomeAssistant,
    entry: ConfigEntry,
    state: PanelState,
    profile: ClientProfile,
) -> bool:
    """Raise or clear the issue of a panel added as the wrong device type.

    Returns whether it stands. A panel that has not reported in this run is
    not judged, and neither is one that names no board and no version either:
    that is not a firmware anything can be said about.
    """
    status = state.status
    if state.reported_at is None:
        return False
    issue_id = async_board_issue_id(entry)
    if (
        board_matches(profile.board, status.board)
        or not status.names_a_build
    ):
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return False

    right = profile_for_board(status.board or TOP_LEVEL_BOARD)
    if right is None:
        translation_key = ISSUE_WRONG_BOARD_UNKNOWN
    elif status.board:
        translation_key = ISSUE_WRONG_BOARD
    else:
        translation_key = ISSUE_WRONG_BOARD_SILENT
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=translation_key,
        translation_placeholders={
            "name": entry.title,
            "device_type": profile.name,
            "reported_board": status.board,
            "firmware": status.app_version,
            "right_type": right.name if right is not None else "",
        },
        learn_more_url=WRONG_BOARD_URL,
    )
    return True


@callback
def async_update_panel_issue(
    hass: HomeAssistant,
    entry: ConfigEntry,
    state: PanelState,
    *,
    loaded_at: float,
    now: float | None = None,
    update_offered: bool = False,
) -> None:
    """Raise or clear the repair issue for one panel's build.

    An undecided verdict deliberately changes nothing. Every Home Assistant
    restart begins with no report and a grace period that has not run out, so
    clearing on undecided would make a real issue disappear for ten minutes
    after every restart and then come back, which reads as a bug rather than
    as a finding.

    `update_offered` is what keeps this from saying the same thing twice. A
    paired ESP32 panel now has a firmware update entity, and when that entity
    is holding out a build the panel can install, the entity *is* the report:
    it names the same defect and it has a button. This issue then steps
    aside. It does not step aside merely because the entity exists — a panel
    on an old contract with no newer build published, or with one held back
    because the integration is older still, would otherwise be behind with
    nothing anywhere saying so. See `update.py`.

    The never-reported case is never suppressed, whatever is on offer. A
    panel that has not spoken has no version to compare, so the update entity
    has nothing to say about it, and this issue is the only thing that does.

    A panel added as the wrong device type gets that issue instead of this
    one. The remedy here is an install, and which image to install is exactly
    what is in doubt.
    """
    profile = panel_profile(entry.data.get(CONF_PROFILE))
    if _async_update_board_issue(hass, entry, state, profile):
        ir.async_delete_issue(hass, DOMAIN, async_panel_issue_id(entry))
        return

    device = dr.async_get(hass).async_get_device(
        identifiers={(DOMAIN, entry.entry_id)}
    )
    verdict = panel_contract_verdict(
        reported_version=state.status.contract_version,
        heard_this_run=state.reported_at is not None,
        # The device's software version is the only record of a panel having
        # ever reported that survives a restart, and it is written by the
        # status endpoint from the report itself. A device that is merely
        # switched off carries one; a device on a build that cannot report
        # never has.
        heard_before=bool(device is not None and device.sw_version),
        seconds_since_load=(time.monotonic() if now is None else now)
        - loaded_at,
    )
    issue_id = async_panel_issue_id(entry)

    if verdict == PANEL_CONTRACT_OK:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    if verdict != PANEL_CONTRACT_OUTDATED:
        return

    reported = state.status.contract_version
    if reported and update_offered:
        # The panel said which contract it speaks, it is behind, and there is
        # a build waiting on its own entity. One statement of one defect.
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return

    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        # A panel that has never said anything and a panel that named an older
        # version are the same defect with different evidence, and a person
        # fixing them needs to be told which one they are looking at — and
        # which of the update procedures theirs is.
        translation_key=(
            f"{ISSUE_PANEL_OUTDATED if reported else ISSUE_PANEL_SILENT}"
            f"_{profile.issue_kind}"
        ),
        translation_placeholders={
            "name": entry.title,
            "panel_contract": str(reported),
            "integration_contract": str(CONTRACT_VERSION),
            # Only the firmware wordings use it, and an unused placeholder
            # costs nothing; passing it for both keeps this one dictionary.
            "installer_url": INSTALLER_URL,
        },
        learn_more_url=DOCUMENTATION_URL.get(
            profile.update_kind, DOCUMENTATION_URL[UPDATE_KIND_FIRMWARE]
        ),
    )


@callback
def async_clear_panel_issue(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Drop the issues of a panel that no longer exists."""
    ir.async_delete_issue(hass, DOMAIN, async_panel_issue_id(entry))
    ir.async_delete_issue(hass, DOMAIN, async_board_issue_id(entry))
