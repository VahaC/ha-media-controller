"""The two devices this integration registers.

A source and a panel are both devices on the integration page, and neither is
hardware this integration talks to directly: a source is the binding to one
Music Assistant player, and a panel is a client that reads it. The panel is
linked to the source it plays from, so the two appear related rather than as
two unconnected devices that happen to share an integration.

That link is not part of the panel's device info. Home Assistant 2026.12
deprecates `via_device` there, and refuses it outright when an entity is added
again after its entity ID changed, because that call starts in Home Assistant's
own code; the panel then loses every entity it has. Its replacement,
`via_device_id`, is unknown to the older releases this integration still runs
on. So the link is written to the device registry by device ID, which every
supported release accepts, and an entity added without one leaves it as it is.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN
from .profiles import ClientProfile

# A source is not hardware. What this integration adds is the binding to one
# Music Assistant player, which is why it is registered as a service and
# appears apart from the panels on the integration page.
CONTROLLER_MODEL = "Media player source"


def _controller_fields(entry: ConfigEntry) -> dict[str, Any]:
    """Describe the device of a source.

    A plain mapping, because the registry takes keywords and unpacking a
    `DeviceInfo` into them is deprecated as well.
    """
    return {
        "identifiers": {(DOMAIN, entry.entry_id)},
        "name": entry.title,
        "manufacturer": "VahaC",
        "model": CONTROLLER_MODEL,
        "entry_type": DeviceEntryType.SERVICE,
    }


def _panel_fields(
    entry: ConfigEntry,
    profile: ClientProfile,
) -> dict[str, Any]:
    """Describe the device of a panel, without the source it is linked to."""
    return {
        "identifiers": {(DOMAIN, entry.entry_id)},
        "name": entry.title,
        "manufacturer": "VahaC",
        "model": profile.name,
    }


def controller_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Return the service shared by the source's own entities."""
    return DeviceInfo(**_controller_fields(entry))


def panel_device_info(
    entry: ConfigEntry,
    profile: ClientProfile,
) -> DeviceInfo:
    """Return the device of one panel client."""
    return DeviceInfo(**_panel_fields(entry, profile))


@callback
def async_link_panel_device(
    hass: HomeAssistant,
    entry: ConfigEntry,
    controller_entry: ConfigEntry,
    profile: ClientProfile,
) -> None:
    """Show a panel as connected via the source it plays from.

    Both devices are made sure of first: a panel may be set up before its
    source is, and on the very first setup neither has an entity to create
    its device. This runs on every setup of the panel, which is also what
    follows a move to another source.
    """
    registry = dr.async_get(hass)
    source = registry.async_get_or_create(
        config_entry_id=controller_entry.entry_id,
        **_controller_fields(controller_entry),
    )
    panel = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        **_panel_fields(entry, profile),
    )
    if panel.via_device_id != source.id:
        registry.async_update_device(panel.id, via_device_id=source.id)
