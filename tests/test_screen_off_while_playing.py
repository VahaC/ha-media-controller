"""The screen timeout during playback: its switch, and what a panel is told.

Two things reach a panel for this: a setting, and whether the player it draws
is playing. The setting is a stored choice like the others. The second one is
where a mistake is expensive without being visible: the config sensor carries
it, every panel reads that sensor about once a second, and a player reports its
position and volume all the time. So most of what is asserted here is that
nothing is written.

The integration is loaded over the same stand-ins for Home Assistant that
`test_panel_firmware.py` uses.
"""

from __future__ import annotations

import importlib
import json
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch

try:
    import test_panel_firmware as stand_ins
except ModuleNotFoundError:  # Run as `python -m unittest tests.<name>`.
    from tests import test_panel_firmware as stand_ins

PLAYER = "media_player.kitchen"
MOVED = "media_player.kitchen_speaker"
KEY = "screen_off_while_playing"


class _SensorEntity(stand_ins._Entity):
    """The part of an entity's life that a subscription hangs on."""

    async def async_added_to_hass(self) -> None:
        self.removers: list = []

    def async_on_remove(self, remover) -> None:
        self.removers.append(remover)


with (
    patch.dict(
        stand_ins.EXPLICIT,
        {"homeassistant.components.sensor": {"SensorEntity": _SensorEntity}},
    ),
    stand_ins._stand_ins(),
):
    sensor = importlib.import_module(f"{stand_ins.PACKAGE}.sensor")
    switch = importlib.import_module(f"{stand_ins.PACKAGE}.switch")

integration = stand_ins.integration
const = stand_ins.const
panel_state = stand_ins.panel_state
profiles = stand_ins.profiles
slots = importlib.import_module(f"{stand_ins.PACKAGE}.slots")


class Hass:
    """A state machine, and the subscriptions somebody holds on it."""

    def __init__(self) -> None:
        self._states: dict[str, types.SimpleNamespace] = {}
        self.watched: list[tuple[list[str], object]] = []
        self.states = types.SimpleNamespace(get=self._states.get)

    def track(self, _hass, entity_ids, action):
        """Stand in for async_track_state_change_event."""
        subscription = (list(entity_ids), action)
        self.watched.append(subscription)
        return lambda: self.watched.remove(subscription)

    def set(self, entity_id: str, state: str | None, **attributes) -> None:
        """Change a state, or remove it, and tell whoever watches it."""
        old = self._states.pop(entity_id, None)
        new = None
        if state is not None:
            new = types.SimpleNamespace(
                state=state, attributes=attributes, name=entity_id
            )
            self._states[entity_id] = new
        event = types.SimpleNamespace(
            data={"entity_id": entity_id, "old_state": old, "new_state": new}
        )
        for entity_ids, action in list(self.watched):
            if entity_id in entity_ids:
                action(event)


class ConfigSensor(sensor.ClientConfigSensor):
    """The config sensor, keeping what it wrote."""

    def __init__(self, client, hass) -> None:
        super().__init__(client, None)
        self.hass = hass
        self.written: list[dict] = []

    def async_write_ha_state(self) -> None:
        self.written.append(self.extra_state_attributes)


class PlayerPlayingTests(unittest.IsolatedAsyncioTestCase):
    """When a panel's config sensor is written because of its player."""

    def setUp(self) -> None:
        self.hass = Hass()
        self.controller = slots.ControllerEntities(PLAYER)
        tracking = patch.object(
            sensor, "async_track_state_change_event", self.hass.track
        )
        tracking.start()
        self.addCleanup(tracking.stop)

    async def add(self, profile=profiles.T560) -> ConfigSensor:
        """Add a config sensor the way Home Assistant does, first state too."""
        panel = panel_state.PanelState() if profile.has_registry else None
        client = slots.ClientConfiguration(
            self.hass, "e", profile, self.controller, panel
        )
        entity = ConfigSensor(client, self.hass)
        await entity.async_added_to_hass()
        entity.async_write_ha_state()
        return entity

    def said(self, entity) -> list[bool]:
        """Return the value each write carried, the first state included."""
        return [payload["player_playing"] for payload in entity.written]

    async def test_playing_and_pausing_are_written(self) -> None:
        self.hass.set(PLAYER, "paused")
        for profile in profiles.PANEL_PROFILES:
            with self.subTest(profile=profile.slug):
                self.hass.set(PLAYER, "paused")
                entity = await self.add(profile)
                self.hass.set(PLAYER, "playing")
                self.hass.set(PLAYER, "paused")
                self.assertEqual(self.said(entity), [False, True, False])

    async def test_nothing_else_about_the_player_is(self) -> None:
        for state in ("playing", "paused"):
            with self.subTest(state=state):
                self.hass.set(PLAYER, state, volume_level=0.2)
                entity = await self.add()
                self.hass.set(PLAYER, state, volume_level=0.3)
                self.hass.set(PLAYER, state, media_position=12)
                self.hass.set(PLAYER, state, media_title="Another")
                self.assertEqual(len(entity.written), 1)

    async def test_one_silence_becoming_another_is_not_written(self) -> None:
        self.hass.set(PLAYER, "paused")
        entity = await self.add()
        for state in ("idle", "off", "unavailable", "unknown", "idle"):
            self.hass.set(PLAYER, state)
        self.assertEqual(self.said(entity), [False])

    async def test_a_player_that_goes_away_is_not_playing(self) -> None:
        for state in ("unavailable", None):
            with self.subTest(state=state):
                self.hass.set(PLAYER, "playing")
                entity = await self.add()
                self.hass.set(PLAYER, state)
                self.assertEqual(self.said(entity), [True, False])

    async def test_a_player_that_is_not_there_yet(self) -> None:
        entity = await self.add()
        self.hass.set(PLAYER, "idle")
        self.hass.set(PLAYER, "playing")
        self.assertEqual(self.said(entity), [False, True])

    async def test_a_source_with_no_player_watches_nothing(self) -> None:
        self.controller = slots.ControllerEntities("")
        entity = await self.add()
        self.assertEqual(self.said(entity), [False])
        self.assertEqual(self.hass.watched, [])

    async def test_the_sensor_follows_the_source_to_another_player(
        self,
    ) -> None:
        # What a renamed player ends as: its old state is removed, and the
        # source is then pointed at the new entity.
        self.hass.set(PLAYER, "playing")
        entity = await self.add()
        self.hass.set(PLAYER, None)
        self.hass.set(MOVED, "playing")
        self.controller.async_set_player_entity(MOVED)
        self.assertEqual(self.said(entity), [True, False, True])
        self.assertEqual(entity.written[-1]["player"], MOVED)
        self.hass.set(PLAYER, "paused")
        self.assertEqual(len(entity.written), 3)
        self.hass.set(MOVED, "paused")
        self.assertEqual(self.said(entity), [True, False, True, False])

    async def test_a_write_for_another_reason_is_not_repeated(self) -> None:
        self.hass.set(PLAYER, "paused")
        entity = await self.add()
        entity._client.panel.set_setting(KEY, False)
        self.hass.set(PLAYER, "paused", volume_level=0.5)
        self.assertEqual(len(entity.written), 2)

    async def test_unloading_leaves_no_subscription(self) -> None:
        self.hass.set(PLAYER, "playing")
        entity = await self.add()
        self.assertEqual(len(self.hass.watched), 1)
        for remover in entity.removers:
            remover()
        self.assertEqual(self.hass.watched, [])
        self.hass.set(PLAYER, "paused")
        self.assertEqual(len(entity.written), 1)
        # Renaming the sensor removes it and adds the same object again.
        await entity.async_added_to_hass()
        self.hass.set(PLAYER, "playing")
        self.assertEqual(self.said(entity), [True, True])

    async def test_a_source_neither_watches_nor_says_it(self) -> None:
        self.hass.set(PLAYER, "playing")
        entity = await self.add(profiles.SOURCE)
        self.assertEqual(self.hass.watched, [])
        self.assertNotIn("player_playing", entity.written[0])

    async def test_playback_never_moves_the_revision(self) -> None:
        # The tablet restarts itself when that number changes.
        self.hass.set(PLAYER, "paused")
        entity = await self.add()
        self.hass.set(PLAYER, "playing")
        entity._client.panel.set_setting(KEY, True)
        self.assertEqual(
            len({payload["revision"] for payload in entity.written}), 1
        )


class SharedSourceTests(unittest.IsolatedAsyncioTestCase):
    """Panels hold one record of their source, and are not reloaded with it."""

    async def test_a_source_moved_to_another_player_tells_its_panels(
        self,
    ) -> None:
        hass = Mock()
        hass.data = {
            const.DOMAIN: {
                const.DATA_RUNTIMES: {},
                const.DATA_CONTROLLER_ENTITIES: {},
            }
        }
        hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
        source = Mock(entry_id="s", options={}, data={"player_entity": PLAYER})
        source.runtime_data.async_shutdown = AsyncMock()
        with patch.object(integration, "is_panel_entry", lambda _entry: False):
            held = integration._async_controller_entities(hass, source)
            listener = Mock()
            held.async_add_listener(listener)
            self.assertTrue(await integration.async_unload_entry(hass, source))
            source.options = {"player_entity": MOVED}
            again = integration._async_controller_entities(hass, source)
            self.assertIs(again, held)
            self.assertEqual(held.player_entity, MOVED)
            listener.assert_called_once()
            await integration.async_remove_entry(hass, source)
        self.assertEqual(
            hass.data[const.DOMAIN][const.DATA_CONTROLLER_ENTITIES], {}
        )


class SwitchTests(unittest.IsolatedAsyncioTestCase):
    """The setting as Home Assistant shows and stores it."""

    async def add(self, profile):
        """Return the switch of one panel, and the panel's config entry."""
        entry = types.SimpleNamespace(entry_id="e", data={"kept": 1})
        entry.runtime_data = types.SimpleNamespace(
            state=panel_state.PanelState(),
            device_info=None,
            client=types.SimpleNamespace(profile=profile),
        )
        added: list = []
        await switch.async_setup_entry(None, entry, added.extend)
        found = [item for item in added if item._attr_unique_id == f"e_{KEY}"]
        self.assertEqual(len(found), 1)
        found[0].hass = Mock()
        found[0].hass.config_entries.async_update_entry = (
            lambda target, data: setattr(target, "data", data)
        )
        return found[0], entry

    async def test_it_shows_what_the_panel_does_until_it_is_used(self) -> None:
        for profile, shown in (
            (profiles.T560, True),
            (profiles.ESP32_S3_PANEL, False),
            (profiles.ESP32_S3_PANEL_43, False),
        ):
            with self.subTest(profile=profile.slug):
                entity, entry = await self.add(profile)
                self.assertIs(entity.is_on, shown)
                state = entry.runtime_data.state
                self.assertNotIn(KEY, state.as_payload()["settings"])

    async def test_a_choice_is_shown_sent_and_stored(self) -> None:
        for profile in profiles.PANEL_PROFILES:
            for value in (True, False):
                with self.subTest(profile=profile.slug, value=value):
                    entity, entry = await self.add(profile)
                    if value:
                        await entity.async_turn_on()
                    else:
                        await entity.async_turn_off()
                    self.assertIs(entity.is_on, value)
                    state = entry.runtime_data.state
                    self.assertIs(state.as_payload()["settings"][KEY], value)
                    self.assertIs(entry.data["panel_settings"][KEY], value)
                    self.assertEqual(entry.data["kept"], 1)

    async def test_it_is_a_setting_and_not_a_reading(self) -> None:
        # Nothing of ours decides its availability, as for the other settings:
        # it keeps its value while the panel is off.
        entity, _entry = await self.add(profiles.T560)
        self.assertEqual(entity._attr_entity_category, "EntityCategory.CONFIG")
        self.assertFalse(
            any("available" in vars(kind) for kind in type(entity).__mro__)
        )

    def test_a_reload_keeps_it(self) -> None:
        # A row missing from that list is deleted from the entity registry.
        entry = types.SimpleNamespace(entry_id="e")
        for profile in profiles.PANEL_PROFILES:
            with self.subTest(profile=profile.slug):
                self.assertIn(
                    ("switch", f"e_{KEY}"),
                    integration._panel_own_entities(entry, profile),
                )

    def test_it_has_a_name_in_both_files(self) -> None:
        for name in ("strings.json", "translations/en.json"):
            with self.subTest(file=name):
                strings = json.loads(
                    (stand_ins.COMPONENT / name).read_text(encoding="utf-8")
                )
                self.assertEqual(
                    strings["entity"]["switch"][KEY]["name"],
                    "Screen off while playing",
                )


if __name__ == "__main__":
    unittest.main()
