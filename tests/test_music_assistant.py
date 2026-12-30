"""The adapter reaches Music Assistant only through its public helper."""

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch


class ServiceValidationError(Exception):
    """Stand-in for homeassistant.exceptions.ServiceValidationError."""


def _module(name, **attributes):
    module = types.ModuleType(name)
    for key, value in attributes.items():
        setattr(module, key, value)
    return module


class MusicAssistantClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(__file__).parents[1] / "custom_components/media_controller"
        package = _module("adapter_test_integration", __path__=[str(root)])
        self.helper = Mock()
        entity_registry = _module("homeassistant.helpers.entity_registry")
        stubs = [
            package,
            _module("homeassistant"),
            _module("homeassistant.components"),
            _module("homeassistant.components.music_assistant"),
            _module(
                "homeassistant.components.music_assistant.helpers",
                get_music_assistant_client=self.helper,
            ),
            _module("homeassistant.config_entries", ConfigEntry=object),
            _module("homeassistant.const", Platform=Mock()),
            _module("homeassistant.core", HomeAssistant=object),
            _module(
                "homeassistant.exceptions",
                ServiceValidationError=ServiceValidationError,
            ),
            _module("homeassistant.helpers", entity_registry=entity_registry),
            entity_registry,
        ]
        with patch.dict(sys.modules, {stub.__name__: stub for stub in stubs}):
            spec = importlib.util.spec_from_file_location(
                "adapter_test_integration.music_assistant",
                root / "music_assistant.py",
            )
            self.module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = self.module
            spec.loader.exec_module(self.module)

        # No attributes at all: reading the Music Assistant entry directly,
        # rather than through the helper, fails the test.
        self.hass = object()
        self.adapter = self.module.MusicAssistantAdapter(
            self.hass, "media_player.kitchen", "ma-entry", "player-1"
        )

    async def test_client_comes_from_the_public_helper(self):
        queues = types.SimpleNamespace(
            get_active_queue=AsyncMock(
                return_value=types.SimpleNamespace(queue_id="queue-1")
            ),
            play_index=AsyncMock(),
        )
        self.helper.return_value = types.SimpleNamespace(player_queues=queues)

        await self.adapter.async_play_queue_item("item-7")

        self.helper.assert_called_once_with(self.hass, "ma-entry")
        queues.play_index.assert_awaited_once_with("queue-1", "item-7")

    async def test_entry_not_ready_is_reported_as_unavailable(self):
        self.helper.side_effect = ServiceValidationError("Entry not loaded")

        for call in (
            self.adapter.async_get_queue(),
            self.adapter.async_get_playlists(),
            self.adapter.async_play_queue_item("item-7"),
        ):
            with self.assertRaisesRegex(
                self.module.MusicAssistantUnavailable,
                "Music Assistant is not loaded",
            ):
                await call


if __name__ == "__main__":
    unittest.main()
