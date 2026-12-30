"""The switches a panel owns.

They look alike and are opposites. *Screen* is the backlight as the panel last
reported it, with a request behind it. *Screen off while playing* is a stored
setting, like the numbers in `number.py`: it is always available, and the panel
adopts it on its next poll.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .panel_entity import PanelEntity, async_store_settings
from .panel_state import SETTING_SCREEN_OFF_WHILE_PLAYING


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the switches of one panel."""
    runtime = entry.runtime_data
    async_add_entities(
        [
            PanelDisplaySwitch(entry, runtime),
            ScreenOffWhilePlayingSwitch(entry, runtime),
        ]
    )


class PanelDisplaySwitch(PanelEntity, SwitchEntity):
    """The backlight of the tablet the panel runs on.

    Turning it here is the same act as pressing the Power button on the
    tablet, and both are visible in the other place: the request travels in
    the panel's configuration, the tablet applies it, and it reports what its
    display actually did. Until that report arrives the switch shows what was
    asked for, so a tap does not appear to do nothing for a second.
    """

    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(self, entry: ConfigEntry, runtime: Any) -> None:
        """Initialize the display switch of one panel."""
        super().__init__(entry, runtime, "screen")

    @property
    def available(self) -> bool:
        """Return whether the tablet is reporting its display state."""
        return self._panel.is_online() and self._panel.status.display_known

    @property
    def is_on(self) -> bool:
        """Return whether the display is lit."""
        return self._panel.status.display_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Ask the panel to light its display."""
        self._panel.request_display(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Ask the panel to turn its display off."""
        self._panel.request_display(False)


class ScreenOffWhilePlayingSwitch(PanelEntity, SwitchEntity):
    """Whether the screen timeout also runs while music plays.

    Until somebody uses it, it shows what this kind of panel does on its own,
    and nothing is sent: the clients differ, and an upgrade must not change
    what any of them does.
    """

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:monitor-off"

    def __init__(self, entry: ConfigEntry, runtime: Any) -> None:
        """Initialize the setting of one panel."""
        super().__init__(entry, runtime, "screen_off_while_playing")
        self._default = runtime.client.profile.screen_off_while_playing

    @property
    def is_on(self) -> bool:
        """Return the stored choice, or what the panel does without one."""
        chosen = self._panel.settings.screen_off_while_playing
        return self._default if chosen is None else chosen

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Let the timeout turn the display off while music plays."""
        self._store(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Keep the display on for as long as music plays."""
        self._store(False)

    def _store(self, value: bool) -> None:
        """Store the choice and let the panel pick it up."""
        settings = self._panel.set_setting(
            SETTING_SCREEN_OFF_WHILE_PLAYING, value
        )
        async_store_settings(self.hass, self._entry, settings)
