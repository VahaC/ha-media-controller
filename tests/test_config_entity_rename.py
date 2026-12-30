"""A panel goes on working when Home Assistant changes its entity IDs.

It happens to every new panel: somebody names the device or puts it in an
area, and Home Assistant offers to change the entity IDs to match. Each entity
is then removed and added again under its new ID, by a call that starts in
Home Assistant's own code.

Two things broke there. Home Assistant 2026.12 refuses the deprecated
`via_device` when its own code is the caller, so not one entity came back. And
the panel had been told the entity ID of its config sensor once, at pairing,
and went on asking for the old one.

Home Assistant is not a dependency of this suite, so the package is loaded
over stand-ins. The ones below keep a state machine, an entity registry and a
device registry, because the order in which those change is what is under test.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
import importlib.abc
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch

COMPONENT = Path(__file__).parents[1] / "custom_components" / "media_controller"
PACKAGE = "media_controller_rename_under_test"
STUBBED = ("homeassistant", "aiohttp", "voluptuous")

PANEL_ID = "a0b7657c1234"
USER = "panel-user"
PUSH_KEY = "9f2c41ab7de05613c8a4021ff37bd9e5"
OLD = "sensor.media_controller_config"
NEW = "sensor.living_room_panel_config"
PLAYER = "media_player.kitchen"
LAMP = "light.desk_lamp"
RID = "a3f1c92d"

# What a device may be described with on every release `hacs.json` allows:
# neither `via_device`, which 2026.12 deprecates, nor `via_device_id`, which
# 2025.12 does not know.
DEVICE_KEYS = {
    "configuration_url",
    "connections",
    "entry_type",
    "hw_version",
    "identifiers",
    "manufacturer",
    "model",
    "model_id",
    "name",
    "serial_number",
    "suggested_area",
    "sw_version",
    "translation_key",
    "translation_placeholders",
}


class _AnyMember(type):
    """Give a stand-in class every constant asked of it."""

    def __getattr__(cls, name: str) -> object:
        if not name.isupper():
            raise AttributeError(name)
        return f"{cls.__name__}.{name}"


class _Generic(metaclass=_AnyMember):
    """A class that can be subclassed, subscripted and constructed anyhow."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Accept whatever the real class would."""

    def __class_getitem__(cls, _item: object) -> type:
        return cls


class _View(_Generic):
    """HomeAssistantView, down to the one method the endpoints call."""

    @staticmethod
    def json(payload: dict, status_code: int = 200) -> types.SimpleNamespace:
        return types.SimpleNamespace(status=status_code, payload=payload)


class _Entity(_Generic):
    """An entity, down to being added, written and removed."""

    async def async_added_to_hass(self) -> None:
        """Do nothing, as the real one does."""

    def async_on_remove(self, function) -> None:
        self.__dict__.setdefault("on_remove", []).append(function)

    def async_write_ha_state(self) -> None:
        self.hass.states.set(
            self.entity_id,
            getattr(self, "native_value", None),
            getattr(self, "extra_state_attributes", None) or {},
        )


class _CoordinatorEntity(_Entity):
    """An entity that reads a coordinator."""

    def __init__(self, coordinator: object) -> None:
        self.coordinator = coordinator


def _entity_class(name: str) -> type:
    """Return a platform's base class; an entity may inherit from two."""
    return type(name, (_Entity,), {})


class States:
    """The state machine and its state-change listeners."""

    def __init__(self) -> None:
        self.held: dict[str, types.SimpleNamespace] = {}
        self.watchers: list[tuple[set[str], object]] = []

    def get(self, entity_id: str):
        return self.held.get(entity_id)

    def set(self, entity_id: str, state: object, attributes: dict) -> None:
        self._change(
            entity_id,
            types.SimpleNamespace(
                state=state, attributes=attributes, name=entity_id
            ),
        )

    def remove(self, entity_id: str) -> None:
        self._change(entity_id, None)

    def _change(self, entity_id: str, new) -> None:
        old = self.held.pop(entity_id, None)
        if new is not None:
            self.held[entity_id] = new
        event = types.SimpleNamespace(
            data={"entity_id": entity_id, "old_state": old, "new_state": new}
        )
        for watched, action in list(self.watchers):
            if entity_id in watched:
                action(event)

    def track(self, entity_ids, action):
        watcher = (set(entity_ids), action)
        self.watchers.append(watcher)
        return lambda: self.watchers.remove(watcher)

    def watched(self, entity_id: str) -> int:
        """Return how many listeners would hear this entity change."""
        return sum(entity_id in ids for ids, _action in self.watchers)


class EntityRegistry:
    """Rows by unique ID, which is what survives a rename."""

    def __init__(self) -> None:
        self.rows: dict[str, types.SimpleNamespace] = {}

    def add(self, entry_id: str, unique_id: str, entity_id: str) -> None:
        self.rows[unique_id] = types.SimpleNamespace(
            id=f"row-{unique_id}",
            entry_id=entry_id,
            domain=entity_id.partition(".")[0],
            unique_id=unique_id,
            entity_id=entity_id,
        )

    def async_get(self, entity_id: str):
        for row in self.rows.values():
            if row.entity_id == entity_id:
                return row
        return None

    def async_get_entity_id(self, domain: str, _platform: str, unique_id: str):
        row = self.rows.get(unique_id)
        return None if row is None or row.domain != domain else row.entity_id


class DeviceRegistry:
    """Devices, through the arguments every supported release accepts."""

    def __init__(self) -> None:
        self.devices: dict[str, types.SimpleNamespace] = {}
        self.updates: list[tuple[str, dict]] = []

    def async_get_or_create(self, *, config_entry_id: str, **info: object):
        unknown = set(info) - DEVICE_KEYS
        if unknown:
            raise TypeError(f"not accepted by every release: {unknown}")
        device = self.devices.get(config_entry_id)
        if device is None:
            device = self.devices[config_entry_id] = types.SimpleNamespace(
                id=f"device-{config_entry_id}",
                via_device_id=None,
                sw_version=None,
                configuration_url=None,
            )
        device.__dict__.update(info)
        return device

    def async_get_device(self, identifiers):
        for device in self.devices.values():
            if device.identifiers & identifiers:
                return device
        return None

    def async_update_device(self, device_id: str, **changes: object) -> None:
        self.updates.append((device_id, changes))
        for device in self.devices.values():
            if device.id == device_id:
                device.__dict__.update(changes)


EXPLICIT = {
    "aiohttp": {
        "ClientError": type("ClientError", (Exception,), {}),
        "web": types.SimpleNamespace(Response=object, Request=object),
    },
    "homeassistant.components.http": {"HomeAssistantView": _View},
    "homeassistant.components.select": {
        "SelectEntity": _entity_class("SelectEntity")
    },
    "homeassistant.components.sensor": {
        "SensorEntity": _entity_class("SensorEntity")
    },
    "homeassistant.core": {"callback": lambda function: function},
    "homeassistant.exceptions": {
        "ConfigEntryNotReady": type("ConfigEntryNotReady", (Exception,), {})
    },
    "homeassistant.helpers.device_registry": {
        "DeviceInfo": dict,
        "async_get": lambda hass: hass.devices,
    },
    "homeassistant.helpers.entity": {"Entity": _Entity},
    "homeassistant.helpers.entity_registry": {
        "EVENT_ENTITY_REGISTRY_UPDATED": "entity_registry_updated",
        "async_get": lambda hass: hass.entities,
        "async_entries_for_config_entry": lambda registry, entry_id: [
            row for row in registry.rows.values() if row.entry_id == entry_id
        ],
    },
    "homeassistant.helpers.event": {
        "async_track_state_change_event": lambda hass, entity_ids, action: (
            hass.states.track(entity_ids, action)
        ),
    },
    "homeassistant.helpers.json": {"json_dumps": json.dumps},
    "homeassistant.helpers.update_coordinator": {
        "CoordinatorEntity": _CoordinatorEntity
    },
}


class _StubModule(types.ModuleType):
    """A module that has every name asked of it."""

    __path__: list[str] = []

    def __getattr__(self, name: str) -> object:
        if name.startswith("__"):
            raise AttributeError(name)
        if f"{self.__name__}.{name}" in EXPLICIT:
            return importlib.import_module(f"{self.__name__}.{name}")
        if name[0].isupper() and not name.isupper():
            value: object = type(name, (_Generic,), {})
        else:
            value = Mock(name=f"{self.__name__}.{name}")
        setattr(self, name, value)
        return value


class _StubFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Answer an import of anything under the names this suite does not have."""

    def find_spec(self, name, path=None, target=None):
        if name.partition(".")[0] not in STUBBED:
            return None
        return importlib.machinery.ModuleSpec(name, self, is_package=True)

    def create_module(self, spec):
        module = _StubModule(spec.name)
        for key, value in EXPLICIT.get(spec.name, {}).items():
            setattr(module, key, value)
        return module

    def exec_module(self, module) -> None:
        """Nothing to run."""


@contextmanager
def _stand_ins():
    """Install the stand-ins for as long as the package is being loaded."""

    def stubbed() -> list[str]:
        return [name for name in sys.modules if name.partition(".")[0] in STUBBED]

    before = {name: sys.modules.pop(name) for name in stubbed()}
    finder = _StubFinder()
    sys.meta_path.insert(0, finder)
    try:
        yield
    finally:
        sys.meta_path.remove(finder)
        for name in stubbed():
            del sys.modules[name]
        sys.modules.update(before)


def _load() -> types.ModuleType:
    """Load the integration package itself, under a name of its own."""
    spec = importlib.util.spec_from_file_location(
        PACKAGE,
        COMPONENT / "__init__.py",
        submodule_search_locations=[str(COMPONENT)],
    )
    assert spec is not None and spec.loader is not None
    package = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE] = package
    with _stand_ins():
        spec.loader.exec_module(package)
        for name in ("select", "sensor"):
            importlib.import_module(f"{PACKAGE}.{name}")
    return package


integration = _load()
const = sys.modules[f"{PACKAGE}.const"]
devices = sys.modules[f"{PACKAGE}.devices"]
panel_push = sys.modules[f"{PACKAGE}.panel_push"]
profiles = sys.modules[f"{PACKAGE}.profiles"]
select = sys.modules[f"{PACKAGE}.select"]
sensor = sys.modules[f"{PACKAGE}.sensor"]
status = sys.modules[f"{PACKAGE}.status"]


def source_entry(entry_id: str = "source", title: str = "Kitchen"):
    """Return the config entry of a source."""
    return types.SimpleNamespace(
        entry_id=entry_id,
        title=title,
        data={"player_entity": PLAYER},
        options={},
    )


def panel_entry(source: str = "source"):
    """Return the config entry of an ESP32 panel with one card."""
    return types.SimpleNamespace(
        entry_id="panel",
        title="Media Controller",
        data={
            const.CONF_ENTRY_TYPE: const.ENTRY_TYPE_PANEL,
            const.CONF_CONTROLLER_ENTRY_ID: source,
            const.CONF_PANEL_ID: PANEL_ID,
            const.CONF_PROFILE: profiles.ESP32_S3_PANEL.slug,
            const.CONF_USER_ID: USER,
            const.CONF_HOST: "192.0.2.10",
            const.CONF_ENTITIES: [
                {"rid": RID, "entity": LAMP, "domain": "light"}
            ],
        },
        options={},
        runtime_data=None,
        async_create_background_task=lambda _hass, coroutine, name: (
            asyncio.ensure_future(coroutine)
        ),
    )


class Home:
    """One Home Assistant: its registries, its states and its entities."""

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.states = States()
        self.entities = EntityRegistry()
        self.devices = DeviceRegistry()
        self.entries = {}
        self.loaded: dict[str, _Entity] = {}
        self.linked_before_platforms: object = None
        self.listeners: list[object] = []
        self.data = {
            const.DOMAIN: {
                const.DATA_PANELS: {},
                const.DATA_CONTROLLER_ENTITIES: {},
                const.DATA_RUNTIMES: {},
            }
        }
        self.bus = types.SimpleNamespace(async_listen=self._listen)
        self.config_entries = types.SimpleNamespace(
            async_get_entry=self.entries.get,
            async_forward_entry_setups=self._forward,
        )

    def _listen(self, _event_type: str, action):
        self.listeners.append(action)
        return lambda: self.listeners.remove(action)

    async def _forward(self, entry, _platforms) -> None:
        """Add the two entities of a panel that name themselves to it."""
        self.linked_before_platforms = self.devices.devices[
            entry.entry_id
        ].via_device_id
        runtime = entry.runtime_data
        await self.add(
            entry,
            sensor.ClientConfigSensor(runtime.client, runtime.device_info),
            OLD,
        )
        await self.add(
            entry,
            select.PanelPlayerSkinSelect(entry, runtime),
            "select.media_controller_player_skin",
        )

    async def add(self, entry, entity, entity_id: str) -> None:
        """Add one entity, keeping the ID an earlier setup registered."""
        unique_id = entity._attr_unique_id
        if unique_id not in self.entities.rows:
            self.entities.add(entry.entry_id, unique_id, entity_id)
        self.loaded[unique_id] = entity
        entity.hass = self
        await self._appear(entity, self.entities.rows[unique_id].entity_id)

    async def _appear(self, entity, entity_id: str) -> None:
        entity.entity_id = entity_id
        # The call Home Assistant makes for every entity it adds.
        self.devices.async_get_or_create(
            config_entry_id=self.entities.async_get(entity_id).entry_id,
            **entity._attr_device_info,
        )
        await entity.async_added_to_hass()
        entity.async_write_ha_state()

    async def rename(
        self,
        unique_id: str,
        entity_id: str,
        *,
        added_again_first: bool = True,
    ) -> None:
        """Change an entity ID the way Home Assistant does.

        The registry changes, and two parties hear of it: the entity, which is
        removed and added again, and whoever listens to the registry.
        """
        row = self.entities.rows[unique_id]
        old, row.entity_id = row.entity_id, entity_id
        event = types.SimpleNamespace(
            data={
                "action": "update",
                "entity_id": entity_id,
                "changes": {"entity_id": old},
            }
        )
        if not added_again_first:
            self._tell(event)
        if (entity := self.loaded.get(unique_id)) is not None:
            for function in entity.__dict__.pop("on_remove", []):
                function()
            self.states.remove(old)
            await self._appear(entity, entity_id)
        if added_again_first:
            self._tell(event)

    def _tell(self, event) -> None:
        for listener in list(self.listeners):
            listener(event)


class HomeTestCase(unittest.IsolatedAsyncioTestCase):
    """A source and a panel that plays from it."""

    async def asyncSetUp(self) -> None:
        self.home = Home()
        self.source = source_entry()
        self.panel = panel_entry()
        for entry in (self.source, self.panel):
            self.home.entries[entry.entry_id] = entry
        self.home.states.set(PLAYER, "paused", {"media_title": "One"})
        self.home.states.set(LAMP, "off", {})

        # What was pushed: the route, the key and the document.
        self.pushed: list[tuple[str, str, dict]] = []

        async def post(_pusher, url: str, key: str, body: str) -> None:
            self.pushed.append(
                (url.partition("192.0.2.10")[2].partition("/")[2], key,
                 json.loads(body))
            )

        for patcher in (
            patch.object(integration, "async_deliver_bootstrap", AsyncMock()),
            patch.object(panel_push, "DEBOUNCE_SECONDS", 0),
            patch.object(panel_push.PanelPusher, "_async_post", post),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    async def set_up_source(self) -> None:
        """Add the two sensors a panel is told to read."""
        controller = integration._async_controller_entities(
            self.home, self.source
        )
        coordinator = types.SimpleNamespace(data=None)
        for kind, name in (
            (sensor.QueueSensor, "queue"),
            (sensor.PlaylistSensor, "playlists"),
        ):
            await self.home.add(
                self.source,
                kind(self.source, coordinator, controller),
                f"sensor.kitchen_{name}",
            )

    async def set_up_panel(self) -> None:
        """Set the panel up, and let it report that it takes pushes."""
        self.assertTrue(
            await integration._async_setup_panel(self.home, self.panel)
        )
        self.panel.runtime_data.state.apply_report({"push_key": PUSH_KEY})
        await self.settle()

    async def settle(self) -> list[tuple[str, str, dict]]:
        """Let deliveries that wait go out; return what went since the last."""
        for _ in range(10):
            await asyncio.sleep(0)
        pushed, self.pushed = self.pushed, []
        return pushed

    def config(self, entity_id: str) -> dict:
        """Return the config payload as a panel would read it."""
        return self.home.states.get(entity_id).attributes


class DeviceTests(HomeTestCase):
    """The two devices, and the link between them."""

    def test_no_device_is_described_with_a_deprecated_key(self) -> None:
        for info in (
            devices.controller_device_info(self.source),
            devices.panel_device_info(self.panel, profiles.ESP32_S3_PANEL),
        ):
            with self.subTest(name=info["name"]):
                self.assertLessEqual(set(info), DEVICE_KEYS)

    async def test_the_panel_is_linked_before_it_has_an_entity(self) -> None:
        # And before the source is set up, which creates its device too.
        await self.set_up_panel()
        self.assertEqual(self.home.linked_before_platforms, "device-source")
        source = self.home.devices.devices["source"]
        self.assertEqual(source.name, "Kitchen")
        self.assertEqual(source.model, devices.CONTROLLER_MODEL)

    async def test_the_link_outlives_a_rename(self) -> None:
        await self.set_up_panel()
        await self.home.rename("panel_config", NEW)
        self.assertEqual(
            self.home.devices.devices["panel"].via_device_id, "device-source"
        )

    async def test_a_link_that_is_right_is_not_written_again(self) -> None:
        await self.set_up_panel()
        await self.panel.runtime_data.async_shutdown()
        self.home.devices.updates.clear()
        await self.set_up_panel()
        self.assertEqual(self.home.devices.updates, [])

    async def test_the_link_follows_a_move_to_another_source(self) -> None:
        await self.set_up_panel()
        self.home.entries["other"] = source_entry("other", "Bedroom")
        self.panel.options = {const.CONF_CONTROLLER_ENTRY_ID: "other"}
        await self.panel.runtime_data.async_shutdown()
        await self.set_up_panel()
        self.assertEqual(
            self.home.devices.devices["panel"].via_device_id, "device-other"
        )


class StatusAnswerTests(HomeTestCase):
    """What a panel is told in return for a report."""

    async def report(self, payload: object, user: str = USER):
        """Post a report as this Home Assistant user."""

        class Request(dict):
            async def json(self) -> object:
                if isinstance(payload, Exception):
                    raise payload
                return payload

        view = status.PanelStatusView(self.home)
        return await view.post(
            Request(hass_user=types.SimpleNamespace(id=user))
        )

    async def test_it_names_the_config_sensor(self) -> None:
        await self.set_up_panel()
        answer = await self.report({"panel_id": PANEL_ID})
        self.assertEqual(answer.status, 200)
        self.assertEqual(answer.payload, {"status": "ok", "config_entity": OLD})

    async def test_it_names_it_by_the_id_it_has_now(self) -> None:
        await self.set_up_panel()
        await self.home.rename("panel_config", NEW)
        answer = await self.report({"panel_id": PANEL_ID})
        self.assertEqual(
            json.dumps(answer.payload, separators=(",", ":")),
            '{"status":"ok","config_entity":"sensor.living_room_panel_config"}',
        )

    async def test_the_key_is_left_out_without_a_sensor(self) -> None:
        await self.set_up_panel()
        del self.home.entities.rows["panel_config"]
        answer = await self.report({"panel_id": PANEL_ID})
        self.assertEqual(answer.status, 200)
        self.assertEqual(answer.payload, {"status": "ok"})

    async def test_a_refusal_says_nothing_more_than_it_did(self) -> None:
        await self.set_up_panel()
        for payload, user, code, word in (
            (ValueError(), USER, 400, "invalid_report"),
            ([], USER, 400, "invalid_report"),
            ({}, USER, 400, "invalid_report"),
            ({"panel_id": PANEL_ID}, "somebody", 403, "wrong_panel"),
            ({"panel_id": "t560_1a2b3c4d"}, USER, 404, "unknown_panel"),
        ):
            with (
                self.subTest(payload=payload, user=user),
                patch.object(status, "_LOGGER"),
            ):
                answer = await self.report(payload, user)
                self.assertEqual(answer.status, code)
                self.assertEqual(answer.payload, {"status": word})


class PushAfterRenameTests(HomeTestCase):
    """The config sensor is followed, whoever hears of the rename first."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.set_up_source()
        await self.set_up_panel()

    async def test_the_config_is_pushed_from_the_new_id(self) -> None:
        for order, entity_id in ((True, NEW), (False, "sensor.hall_config")):
            with self.subTest(added_again_first=order):
                with patch.object(panel_push, "_LOGGER") as logger:
                    await self.home.rename(
                        "panel_config", entity_id, added_again_first=order
                    )
                    pushed = await self.settle()
                # Once, and with no word about an ID that has no state.
                logger.warning.assert_not_called()
                self.assertEqual(
                    [(path, key) for path, key, _document in pushed],
                    [("api/push/config", PUSH_KEY)],
                )
                self.assertEqual(
                    pushed[0][2]["attributes"], self.config(entity_id)
                )

    async def test_nothing_is_sent_before_the_sensor_is_back(self) -> None:
        # The registry has the new ID a moment before the state machine does.
        self.home.entities.rows["panel_config"].entity_id = NEW
        self.home.states.remove(OLD)
        self.panel.runtime_data.pusher.async_follow_rename()
        with patch.object(panel_push, "_LOGGER") as logger:
            self.assertEqual(await self.settle(), [])
        logger.warning.assert_not_called()
        self.home.states.set(NEW, "ok", {"player": PLAYER})
        self.assertEqual(
            [path for path, _key, _document in await self.settle()],
            ["api/push/config"],
        )

    async def test_later_changes_are_still_pushed(self) -> None:
        for order, entity_id in ((True, NEW), (False, "sensor.hall_config")):
            with self.subTest(added_again_first=order):
                await self.home.rename(
                    "panel_config", entity_id, added_again_first=order
                )
                await self.settle()
                title = f"after {entity_id}"
                self.home.states.set(PLAYER, "paused", {"media_title": title})
                pushed = await self.settle()
                self.assertEqual(
                    [
                        (path, document["attributes"])
                        for path, _key, document in pushed
                    ],
                    [("api/push/player", {"media_title": title})],
                )
                self.panel.runtime_data.state.request_restart()
                self.assertEqual(
                    [path for path, _key, _document in await self.settle()],
                    ["api/push/config"],
                )

    async def test_the_old_id_is_left_alone(self) -> None:
        await self.home.rename("panel_config", NEW)
        self.assertEqual(self.home.states.watched(OLD), 0)
        self.assertEqual(self.home.states.watched(NEW), 1)

    async def test_another_rename_changes_nothing(self) -> None:
        self.home.entities.add("elsewhere", "door", "binary_sensor.door")
        watchers = list(self.home.states.watchers)
        await self.home.rename("door", "binary_sensor.front_door")
        self.assertEqual(self.home.states.watchers, watchers)
        self.assertEqual(await self.settle(), [])

    async def test_nothing_is_watched_after_an_unload(self) -> None:
        await self.home.rename("panel_config", NEW)
        await self.panel.runtime_data.async_shutdown()
        self.assertEqual(self.home.states.watched(NEW), 0)
        self.assertEqual(self.home.listeners, [])


class PayloadAfterRenameTests(HomeTestCase):
    """The payload names every entity by the ID it has now."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.set_up_source()
        await self.set_up_panel()

    async def test_the_entities_it_names_are_followed(self) -> None:
        for unique_id, key, entity_id in (
            ("source_queue", "queue", "sensor.hall_queue"),
            ("source_playlists", "playlists", "sensor.hall_playlists"),
            ("panel_player_skin", "skin_select", "select.hall_player_skin"),
        ):
            for order in (True, False):
                with self.subTest(key=key, added_again_first=order):
                    renamed = f"{entity_id}_{int(order)}"
                    self.assertNotEqual(self.config(OLD)[key], renamed)
                    await self.home.rename(
                        unique_id, renamed, added_again_first=order
                    )
                    self.assertEqual(self.config(OLD)[key], renamed)

    async def test_they_are_followed_with_the_whole_device(self) -> None:
        # What Home Assistant does when the device is named: one after the
        # other, and the config sensor is not necessarily the last.
        await self.home.rename("panel_config", NEW)
        await self.home.rename("panel_player_skin", "select.living_room_skin")
        self.assertEqual(
            self.config(NEW)["skin_select"], "select.living_room_skin"
        )

    async def test_the_cards_go_on_moving(self) -> None:
        # The sensor is the same object before and after, so what it watched
        # has to be watched again.
        await self.home.rename("panel_config", NEW)
        self.home.states.set(LAMP, "on", {})
        self.assertEqual(self.config(NEW)["room_states"], {RID: ["on"]})

    async def test_playback_goes_on_moving(self) -> None:
        await self.home.rename("panel_config", NEW)
        self.home.states.set(PLAYER, "playing", {})
        self.assertIs(self.config(NEW)["player_playing"], True)


if __name__ == "__main__":
    unittest.main()
