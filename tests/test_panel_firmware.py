"""Two boards on one version number, through the code that serves an image.

`test_firmware_release.py` covers the rules on their own. What is covered here
is what stands on them: the shared index, the two endpoints, the update entity
and the setup of a panel entry. Every one of them used to know an image by its
version, and a version stopped naming one when the second board arrived.

The mistake these tests exist for is quiet. An image for the wrong board
downloads, matches its digest, installs, joins the Wi-Fi and confirms itself;
all that is wrong is that the screen stays black until somebody brings a
cable.

Home Assistant is not a dependency of this suite, so the package is loaded
over stand-ins for it. They supply names and nothing else: every rule that is
asserted on is the integration's own.
"""

from __future__ import annotations

from contextlib import contextmanager
import enum
import hashlib
import importlib.abc
import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch

COMPONENT = Path(__file__).parents[1] / "custom_components" / "media_controller"
PACKAGE = "media_controller_boards_under_test"
STUBBED = ("homeassistant", "aiohttp", "voluptuous")

BOARD_480 = "esp32-s3-4848s040"
BOARD_43 = "waveshare-s3-touch-lcd-4.3"
SITE = "https://vahac.github.io/ha-media-controller/"
VERSION = "0.7.0"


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


class _Response(types.SimpleNamespace):
    """aiohttp.web.Response, as the arguments it was made with."""

    status = 200


class _Entity(_Generic):
    """The part of an entity these tests let run."""

    def async_write_ha_state(self) -> None:
        """Do nothing: no state machine is listening."""


class _Feature(enum.IntFlag):
    INSTALL = 1
    PROGRESS = 4
    RELEASE_NOTES = 16


class HomeAssistantError(Exception):
    """Stand-in for homeassistant.exceptions.HomeAssistantError."""


EXPLICIT = {
    "aiohttp": {
        "ClientError": type("ClientError", (Exception,), {}),
        "web": types.SimpleNamespace(Response=_Response, Request=object),
    },
    "homeassistant.components.http": {"HomeAssistantView": _View},
    "homeassistant.components.update": {
        "UpdateEntity": _Entity,
        "UpdateEntityFeature": _Feature,
    },
    "homeassistant.components.number": {"NumberEntity": _Entity},
    "homeassistant.core": {"callback": lambda function: function},
    "homeassistant.exceptions": {"HomeAssistantError": HomeAssistantError},
    # Not the same class as the platforms': an entity inherits from both.
    "homeassistant.helpers.entity": {"Entity": type("Entity", (_Generic,), {})},
}


class _StubModule(types.ModuleType):
    """A module that has every name asked of it."""

    __path__: list[str] = []

    def __getattr__(self, name: str) -> object:
        if name.startswith("__"):
            raise AttributeError(name)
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
        for name in ("number", "update"):
            importlib.import_module(f"{PACKAGE}.{name}")
    return package


integration = _load()
compatibility = sys.modules[f"{PACKAGE}.compatibility"]
const = sys.modules[f"{PACKAGE}.const"]
number = sys.modules[f"{PACKAGE}.number"]
panel_firmware = sys.modules[f"{PACKAGE}.panel_firmware"]
panel_state = sys.modules[f"{PACKAGE}.panel_state"]
profiles = sys.modules[f"{PACKAGE}.profiles"]
status = sys.modules[f"{PACKAGE}.status"]
update = sys.modules[f"{PACKAGE}.update"]

PROFILE_480 = profiles.ESP32_S3_PANEL
PROFILE_43 = profiles.ESP32_S3_PANEL_43

# One size, so that nothing but the bytes and their digests differ.
IMAGE_480 = b"\xe9" + b"square--" * 10_000
IMAGE_43 = b"\xe9" + b"wide----" * 10_000
PATH_480 = f"firmware/{VERSION}/media-controller-paired.ota.bin"
PATH_43 = f"firmware/{VERSION}/{BOARD_43}/media-controller-waveshare-4.3.ota.bin"


def report(board: object = None, *, version="0.6.22", contract=9) -> dict:
    """Return a status report, with no `board` in it unless one is given."""
    document = {"version": version, "contract_version": contract}
    if board is not None:
        document["board"] = board
    return document


def own_report(profile, **changes) -> dict:
    """Return what a panel says that was added as what it is.

    The 480x480 one says nothing of its board, as every firmware does that
    was released before there was a second.
    """
    return report(BOARD_43 if profile is PROFILE_43 else None, **changes)


def entry(image: bytes, path: str, *, version=VERSION, contract=9) -> dict:
    """Return one index entry for some bytes."""
    return {
        "version": version,
        "contract_version": contract,
        "manifest": f"firmware/{version}/manifest.json",
        "ota": {
            "path": path,
            "size": len(image),
            "sha256": hashlib.sha256(image).hexdigest(),
            "md5": hashlib.md5(image, usedforsecurity=False).hexdigest(),
        },
    }


def document(**changes: object) -> dict:
    """Return an index offering both boards the same version."""
    return {
        "latest": VERSION,
        "builds": [entry(IMAGE_480, PATH_480)],
        "boards": {
            BOARD_43: {"latest": VERSION, "builds": [entry(IMAGE_43, PATH_43)]}
        },
        **changes,
    }


class Site:
    """The installer site, as the session Home Assistant would open to it."""

    def __init__(self, index: object) -> None:
        self.index = index
        self.files = {SITE + PATH_480: IMAGE_480, SITE + PATH_43: IMAGE_43}
        self.requested: list[str] = []

    def get(self, url: str, timeout: object = None) -> "Site":
        self.requested.append(url)
        self._body = self.files.get(url, b"")
        return self

    async def __aenter__(self) -> "Site":
        return self

    async def __aexit__(self, *_error: object) -> None:
        return None

    def raise_for_status(self) -> None:
        return None

    async def json(self, content_type: object = None) -> object:
        return self.index

    @property
    def content(self) -> "Site":
        return self

    async def read(self, size: int) -> bytes:
        chunk, self._body = self._body[:size], self._body[size:]
        return chunk


class PanelTestCase(unittest.IsolatedAsyncioTestCase):
    """One installation, one site and as many panels as a test adds."""

    def setUp(self) -> None:
        self.site = Site(document())
        session = patch.object(
            panel_firmware, "async_get_clientsession", lambda _hass: self.site
        )
        session.start()
        self.addCleanup(session.stop)
        self.hass = types.SimpleNamespace(
            data={const.DOMAIN: {const.DATA_PANELS: {}}}
        )
        self.index = panel_firmware.async_firmware_index(self.hass)

    def offer(self, board: str):
        """Return what a panel is offered that is on the board it says."""
        said = panel_state.PanelStatus(
            app_version="0.6.22", contract_version=9, board=board
        )
        return self.index.offer(board, said)

    def add_panel(self, panel_id: str, profile, said: dict | None = None):
        """Register a panel that has reported a build older than the site's."""
        state = panel_state.PanelState()
        state.apply_report(own_report(profile) if said is None else said)
        status.async_register_panel(
            self.hass, panel_id, state, f"user-{panel_id}", "entry", profile.board
        )
        runtime = types.SimpleNamespace(
            state=state,
            device_info=None,
            client=types.SimpleNamespace(profile=profile),
        )
        config_entry = types.SimpleNamespace(
            entry_id=f"entry-{panel_id}",
            title=panel_id,
            data={"profile": profile.slug},
            runtime_data=runtime,
        )
        return config_entry

    async def update_entity(self, config_entry):
        """Return the update entity of a panel, or None when it has none."""
        added: list[object] = []
        await update.async_setup_entry(self.hass, config_entry, added.extend)
        return added[0] if added else None

    async def manifest(self, panel_id: str):
        """Ask for the manifest as the panel itself."""
        view = panel_firmware.PanelFirmwareManifestView(self.hass)
        user = types.SimpleNamespace(id=f"user-{panel_id}")
        return await view.get({"hass_user": user}, panel_id)

    async def image(self, panel_id: str, path: str):
        """Fetch the image a manifest named."""
        view = panel_firmware.PanelFirmwareImageView(self.hass)
        return await view.get(None, panel_id, path.rpartition("/")[2])


class IndexTests(PanelTestCase):
    """The one index both boards are read from, and the images it holds."""

    async def test_each_board_is_offered_its_own_build(self) -> None:
        await self.index.async_refresh()
        square = self.offer(BOARD_480)
        wide = self.offer(BOARD_43)
        self.assertEqual((square.version, wide.version), (VERSION, VERSION))
        self.assertEqual((square.path, wide.path), (PATH_480, PATH_43))

    async def test_an_index_with_no_boards_offers_the_new_one_nothing(
        self,
    ) -> None:
        self.site.index = document()
        del self.site.index["boards"]
        await self.index.async_refresh()
        self.assertTrue(self.index.loaded)
        self.assertIsNone(self.offer(BOARD_43))
        self.assertEqual(
            self.offer(BOARD_480).path, PATH_480
        )

    async def test_a_malformed_boards_is_no_update_and_no_exception(
        self,
    ) -> None:
        for boards in (None, [], "x", 7, {BOARD_43: []}, {BOARD_43: {}}):
            with self.subTest(boards=boards):
                self.site.index = document(boards=boards)
                await self.index.async_refresh()
                self.assertIsNone(self.offer(BOARD_43))
                self.assertIsNotNone(self.offer(BOARD_480))

    async def test_a_profile_with_no_board_is_offered_nothing(self) -> None:
        await self.index.async_refresh()
        self.assertIsNone(self.offer(""))

    async def test_a_change_to_one_board_is_noticed(self) -> None:
        listener = Mock()
        self.index.add_listener(listener)
        await self.index.async_refresh()
        await self.index.async_refresh()
        listener.assert_called_once()
        self.site.index = document(
            boards={BOARD_43: {"builds": [entry(IMAGE_43, PATH_43, version="0.7.1")]}}
        )
        await self.index.async_refresh()
        self.assertEqual(listener.call_count, 2)

    async def test_one_version_is_held_as_two_images(self) -> None:
        await self.index.async_refresh()
        for board in (BOARD_480, BOARD_43):
            await self.index.async_prepare(self.offer(board))
        self.assertEqual(
            self.index.prepared(BOARD_480, VERSION).payload, IMAGE_480
        )
        self.assertEqual(
            self.index.prepared(BOARD_43, VERSION).payload, IMAGE_43
        )

    async def test_two_panels_of_one_board_still_download_once(self) -> None:
        await self.index.async_refresh()
        offer = self.offer(BOARD_480)
        await self.index.async_prepare(offer)
        await self.index.async_prepare(offer)
        self.assertEqual(self.site.requested.count(SITE + PATH_480), 1)

    async def test_an_image_of_one_board_is_not_held_for_the_other(self) -> None:
        await self.index.async_refresh()
        await self.index.async_prepare(self.offer(BOARD_480))
        self.assertIsNone(self.index.prepared(BOARD_43, VERSION))

    async def test_an_image_is_dropped_without_the_other_boards(self) -> None:
        await self.index.async_refresh()
        for board in (BOARD_480, BOARD_43):
            await self.index.async_prepare(self.offer(board))
        held = self.index.prepared(BOARD_480, VERSION)
        held.prepared_at -= panel_state.UPDATE_TIMEOUT_SECONDS + 1.0
        self.assertIsNone(self.index.prepared(BOARD_480, VERSION))
        self.assertEqual(
            self.index.prepared(BOARD_43, VERSION).payload, IMAGE_43
        )


class EndpointTests(PanelTestCase):
    """What a panel is told, and what it is then handed."""

    async def asyncSetUp(self) -> None:
        await self.index.async_refresh()
        self.square = self.add_panel("aaaaaaaaaaaa", PROFILE_480)
        self.wide = self.add_panel("bbbbbbbbbbbb", PROFILE_43)

    async def install(self, config_entry) -> None:
        """Press Install on one panel."""
        entity = await self.update_entity(config_entry)
        await entity.async_install(None, False)

    async def test_each_panel_is_served_its_own_image(self) -> None:
        await self.install(self.square)
        await self.install(self.wide)
        # Both manifests before either image, so that a shared key anywhere
        # would have had its chance to be overwritten.
        answers = {
            panel_id: await self.manifest(panel_id)
            for panel_id in ("aaaaaaaaaaaa", "bbbbbbbbbbbb")
        }
        for panel_id, board, image in (
            ("bbbbbbbbbbbb", BOARD_43, IMAGE_43),
            ("aaaaaaaaaaaa", BOARD_480, IMAGE_480),
        ):
            with self.subTest(board=board):
                payload = answers[panel_id].payload
                self.assertEqual(payload["status"], "ok")
                self.assertEqual(payload["version"], VERSION)
                self.assertEqual(payload["board"], board)
                self.assertEqual(
                    payload["sha256"], hashlib.sha256(image).hexdigest()
                )
                served = await self.image(panel_id, payload["path"])
                self.assertEqual(served.body, image)

    async def test_a_panel_waits_rather_than_take_the_other_image(self) -> None:
        # The other board's image is held under the very version this panel
        # was asked to install, and its own is not there.
        await self.install(self.square)
        self.wide.runtime_data.state.request_update(VERSION)
        answer = await self.manifest("bbbbbbbbbbbb")
        self.assertEqual(answer.status, 503)
        self.assertEqual(answer.payload, {"status": "not_ready"})

    async def test_a_nonce_is_no_use_to_the_other_panel(self) -> None:
        await self.install(self.square)
        await self.install(self.wide)
        path = (await self.manifest("aaaaaaaaaaaa")).payload["path"]
        refused = await self.image("bbbbbbbbbbbb", path)
        self.assertEqual(refused.status, 404)

    async def test_a_nonce_dies_with_the_kind_of_panel_it_was_for(self) -> None:
        # Removed and added again as the other device type, which is how a
        # wrong answer on the pairing form is put right.
        await self.install(self.square)
        path = (await self.manifest("aaaaaaaaaaaa")).payload["path"]
        self.add_panel("aaaaaaaaaaaa", PROFILE_43)
        refused = await self.image("aaaaaaaaaaaa", path)
        self.assertEqual(refused.status, 404)

    async def test_the_command_still_carries_a_version_alone(self) -> None:
        await self.install(self.wide)
        payload = self.wide.runtime_data.state.commands.as_payload()
        self.assertEqual(set(payload["update"]), {"version", "at"})


# A panel, by what it was added as and what it reports, that must be given
# nothing at any step.
WRONG_BOARDS = {
    "an older 480x480 panel added as 4.3 inch": (PROFILE_43, None),
    "a 480x480 panel added as 4.3 inch": (PROFILE_43, BOARD_480),
    "a 4.3 inch panel added as 480x480": (PROFILE_480, BOARD_43),
    "a board nobody knows": (PROFILE_480, "some-other-board"),
    "a board that cannot be read": (PROFILE_480, 43),
}


class WrongBoardTests(PanelTestCase):
    """A panel that is not on the board it was added as."""

    async def asyncSetUp(self) -> None:
        await self.index.async_refresh()

    async def test_an_older_480_panel_is_updated_as_before(self) -> None:
        # Everything from before the field, and the first build that has it.
        for said in (
            report(version="0.6.0"),
            report(version="0.6.22"),
            report(BOARD_480, version="0.6.23"),
        ):
            with self.subTest(said=said):
                panel = self.add_panel("a", PROFILE_480, said)
                entity = await self.update_entity(panel)
                self.assertEqual(entity.latest_version, VERSION)
                await entity.async_install(None, False)
                answer = (await self.manifest("a")).payload
                self.assertEqual(answer["status"], "ok")
                served = await self.image("a", answer["path"])
                self.assertEqual(served.body, IMAGE_480)

    async def test_a_43_panel_of_the_right_type_gets_its_own_build(self) -> None:
        panel = self.add_panel("b", PROFILE_43, report(BOARD_43))
        entity = await self.update_entity(panel)
        self.assertEqual(entity.latest_version, VERSION)
        await entity.async_install(None, False)
        answer = (await self.manifest("b")).payload
        self.assertEqual(answer["board"], BOARD_43)
        served = await self.image("b", answer["path"])
        self.assertEqual(served.body, IMAGE_43)

    async def test_nothing_is_offered(self) -> None:
        for name, (profile, board) in WRONG_BOARDS.items():
            with self.subTest(name):
                panel = self.add_panel("p", profile, report(board))
                entity = await self.update_entity(panel)
                self.assertIsNone(entity._offer)
                # Neither up to date nor held back by the contract: nothing
                # that is published for that board says anything about it.
                self.assertEqual(entity.installed_version, "0.6.22")
                self.assertIsNone(entity.latest_version)
                self.assertEqual(
                    set(entity.extra_state_attributes), {"installer_url"}
                )

    async def test_nothing_is_offered_before_the_first_report(self) -> None:
        for profile in (PROFILE_480, PROFILE_43):
            with self.subTest(profile=profile.slug):
                entity = await self.update_entity(self.add_panel("p", profile, {}))
                self.assertIsNone(entity._offer)
                # Nor is it called the wrong type: it has not said yet.
                with self.assertRaisesRegex(HomeAssistantError, "no newer"):
                    await entity.async_install(None, False)

    async def test_install_says_why_and_downloads_nothing(self) -> None:
        for name, (profile, board) in WRONG_BOARDS.items():
            with self.subTest(name):
                panel = self.add_panel("p", profile, report(board))
                entity = await self.update_entity(panel)
                with self.assertRaisesRegex(HomeAssistantError, "wrong device"):
                    await entity.async_install(VERSION, False)
                self.assertEqual(
                    panel.runtime_data.state.commands.as_payload(), {}
                )
        self.assertEqual(len(self.site.requested), 1)

    async def test_the_manifest_is_refused(self) -> None:
        # Both images are held and the version is already in the command, so
        # nothing but the board is left to stop it.
        for board in (BOARD_480, BOARD_43):
            await self.index.async_prepare(self.offer(board))
        for name, (profile, board) in WRONG_BOARDS.items():
            with self.subTest(name):
                panel = self.add_panel("p", profile, report(board))
                panel.runtime_data.state.request_update(VERSION)
                with self.assertLogs(panel_firmware._LOGGER, "WARNING"):
                    answer = await self.manifest("p")
                self.assertEqual(answer.status, 409)
                self.assertEqual(answer.payload, {"status": "wrong_board"})
                self.assertEqual(self.index.nonces.nonces, {})

    async def test_the_image_is_refused(self) -> None:
        for board in (BOARD_480, BOARD_43):
            await self.index.async_prepare(self.offer(board))
        for name, (profile, board) in WRONG_BOARDS.items():
            with self.subTest(name):
                self.add_panel("p", profile, report(board))
                nonce = self.index.nonces.issue("p", profile.board, VERSION)
                refused = await self.image("p", f"/{nonce}")
                self.assertEqual(refused.status, 404)
                self.assertFalse(hasattr(refused, "body"))


class UpdateEntityTests(PanelTestCase):
    """What Settings → Updates says about each board."""

    async def test_only_its_own_image_is_downloaded(self) -> None:
        await self.index.async_refresh()
        entity = await self.update_entity(self.add_panel("b", PROFILE_43))
        self.assertEqual(entity.latest_version, VERSION)
        await entity.async_install(VERSION, False)
        self.assertIn(SITE + PATH_43, self.site.requested)
        self.assertNotIn(SITE + PATH_480, self.site.requested)

    async def test_a_board_missing_from_the_index_is_offered_nothing(
        self,
    ) -> None:
        del self.site.index["boards"]
        await self.index.async_refresh()
        entity = await self.update_entity(self.add_panel("b", PROFILE_43))
        self.assertEqual(entity.latest_version, "0.6.22")
        # Not held back either: nothing newer exists for this board, whatever
        # number the other one has reached.
        self.assertEqual(set(entity.extra_state_attributes), {"installer_url"})
        with self.assertRaises(HomeAssistantError):
            await entity.async_install(None, False)
        self.assertEqual(len(self.site.requested), 1)

    async def test_a_held_back_build_is_the_boards_own(self) -> None:
        self.site.index = document(
            builds=[entry(IMAGE_480, PATH_480, version="0.8.0", contract=99)],
            boards={
                BOARD_43: {
                    "builds": [
                        entry(IMAGE_43, PATH_43, version="0.9.0", contract=98)
                    ]
                }
            },
        )
        await self.index.async_refresh()
        for profile, version, contract in (
            (PROFILE_480, "0.8.0", 99),
            (PROFILE_43, "0.9.0", 98),
        ):
            with self.subTest(profile=profile.slug):
                entity = await self.update_entity(self.add_panel("x", profile))
                attributes = entity.extra_state_attributes
                self.assertEqual(attributes["held_back_version"], version)
                self.assertEqual(
                    attributes["held_back_contract_version"], contract
                )

    async def test_the_esphome_question_is_not_asked_of_the_new_board(
        self,
    ) -> None:
        await self.index.async_refresh()
        square = await self.update_entity(self.add_panel("a", PROFILE_480))
        wide = await self.update_entity(self.add_panel("b", PROFILE_43))
        self.assertIn("ESPHome", await square.async_release_notes())
        self.assertIsNone(await wide.async_release_notes())
        self.assertEqual(
            square._attr_supported_features,
            _Feature.INSTALL | _Feature.PROGRESS | _Feature.RELEASE_NOTES,
        )
        self.assertEqual(
            wide._attr_supported_features, _Feature.INSTALL | _Feature.PROGRESS
        )

    async def test_a_tablet_has_no_firmware_entity(self) -> None:
        self.assertIsNone(
            await self.update_entity(self.add_panel("t", profiles.T560))
        )


class BrightnessTests(PanelTestCase):
    """A backlight that only switches has no number to set it with."""

    async def numbers(self, profile) -> set[str]:
        """Return the unique-ID suffixes of the numbers a panel gets."""
        added: list[object] = []
        config_entry = self.add_panel("p", profile)
        await number.async_setup_entry(self.hass, config_entry, added.extend)
        prefix = f"{config_entry.entry_id}_"
        return {item._attr_unique_id.removeprefix(prefix) for item in added}

    async def test_only_a_dimmable_backlight_gets_a_level(self) -> None:
        for profile in profiles.PANEL_PROFILES:
            with self.subTest(profile=profile.slug):
                self.assertEqual(
                    "screen_brightness" in await self.numbers(profile),
                    profile is not PROFILE_43,
                )

    async def test_nothing_else_about_the_numbers_differs(self) -> None:
        self.assertEqual(
            await self.numbers(PROFILE_480) - await self.numbers(PROFILE_43),
            {"screen_brightness"},
        )

    def test_the_orphan_rule_agrees_with_the_platform(self) -> None:
        # What is not listed is deleted from the entity registry on every
        # setup, and a listed row nothing creates would stay unavailable.
        config_entry = types.SimpleNamespace(entry_id="e")
        row = ("number", "e_screen_brightness")
        for profile in profiles.PANEL_PROFILES:
            with self.subTest(profile=profile.slug):
                kept = integration._panel_own_entities(config_entry, profile)
                self.assertEqual(row in kept, profile.can_dim)


class PanelSetupTests(unittest.IsolatedAsyncioTestCase):
    """An entry on disk, taken through the setup that reads its profile."""

    async def set_up(self, slug: str | None):
        """Set a stored panel up; return its registration and lost rows."""
        entry_data = {"panel_id": "aabbcc", "user_id": "u"}
        if slug is not None:
            entry_data["profile"] = slug
        config_entry = Mock(entry_id="e", title="Kitchen", options={})
        config_entry.data = {**entry_data, "controller_entry_id": "c"}
        rows = [
            types.SimpleNamespace(
                domain=domain, unique_id=f"e_{key}", entity_id=f"{domain}.{key}"
            )
            for domain, key in (
                ("sensor", "config"),
                ("number", "screen_brightness"),
                ("number", "screen_off"),
                ("update", "firmware"),
            )
        ]
        registry = Mock()
        hass = Mock()
        hass.data = {
            const.DOMAIN: {
                const.DATA_PANELS: {},
                const.DATA_CONTROLLER_ENTITIES: {},
            }
        }
        hass.config_entries.async_forward_entry_setups = AsyncMock()
        with (
            patch.object(
                integration, "is_panel_entry", lambda item: item is config_entry
            ),
            patch.object(integration, "async_deliver_bootstrap", Mock()),
            patch.object(integration, "async_start_push", Mock()),
            patch.object(integration.er, "async_get", lambda _hass: registry),
            patch.object(
                integration.er,
                "async_entries_for_config_entry",
                lambda _registry, _entry_id: rows,
            ),
        ):
            self.assertTrue(
                await integration._async_setup_panel(hass, config_entry)
            )
        removed = [call.args[0] for call in registry.async_remove.call_args_list]
        return hass.data[const.DOMAIN][const.DATA_PANELS]["aabbcc"], removed

    async def test_an_entry_from_before_the_second_board_is_untouched(
        self,
    ) -> None:
        registration, removed = await self.set_up("esp32_s3_panel")
        self.assertEqual(registration.board, BOARD_480)
        self.assertEqual(removed, [])

    async def test_a_tablet_keeps_its_brightness_and_has_no_board(self) -> None:
        for slug in ("t560", None):
            with self.subTest(slug=slug):
                registration, removed = await self.set_up(slug)
                self.assertEqual(registration.board, "")
                self.assertEqual(removed, [])

    async def test_the_new_board_is_registered_as_itself(self) -> None:
        registration, removed = await self.set_up("esp32_s3_panel_43")
        self.assertEqual(registration.board, BOARD_43)
        self.assertEqual(removed, ["number.screen_brightness"])


class RepairIssueTests(unittest.TestCase):
    """The remedy a stale panel's issue names is one that exists for it."""

    def issue_key(self, profile, contract: int) -> str:
        """Return the translation key raised for a panel on this contract."""
        state = panel_state.PanelState()
        if contract:
            state.apply_report(own_report(profile, contract=contract))
        config_entry = types.SimpleNamespace(
            entry_id="e", title="Kitchen", data={"profile": profile.slug}
        )
        registry = Mock()
        registry.async_get_device.return_value = None
        with (
            patch.object(compatibility.dr, "async_get", lambda _hass: registry),
            patch.object(compatibility.ir, "async_create_issue") as create,
        ):
            compatibility.async_update_panel_issue(
                None, config_entry, state, loaded_at=0.0, now=10_000.0
            )
        return create.call_args.kwargs["translation_key"]

    def test_the_wording_follows_the_panel(self) -> None:
        for profile, kind in (
            (profiles.T560, "tablet"),
            (PROFILE_480, "firmware"),
            (PROFILE_43, "installer"),
        ):
            with self.subTest(profile=profile.slug):
                self.assertEqual(
                    self.issue_key(profile, 8), f"panel_contract_outdated_{kind}"
                )
                self.assertEqual(
                    self.issue_key(profile, 0), f"panel_never_reported_{kind}"
                )


class WrongBoardIssueTests(unittest.TestCase):
    """What the owner is told about a panel added as the wrong type."""

    def setUp(self) -> None:
        # The issues that stand, by ID, kept the way the registry keeps them.
        self.issues: dict[str, dict] = {}
        registry = Mock()
        registry.async_get_device.return_value = None
        for target, name, value in (
            (compatibility.dr, "async_get", lambda _hass: registry),
            (
                compatibility.ir,
                "async_create_issue",
                lambda _hass, _domain, key, **issue: self.issues.update(
                    {key: issue}
                ),
            ),
            (
                compatibility.ir,
                "async_delete_issue",
                lambda _hass, _domain, key: self.issues.pop(key, None),
            ),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def panel(self, profile):
        return types.SimpleNamespace(
            entry_id="e", title="Kitchen", data={"profile": profile.slug}
        )

    def judge(self, profile, state) -> dict[str, dict]:
        """Run the check a panel's timer runs, ten minutes in."""
        compatibility.async_update_panel_issue(
            None, self.panel(profile), state, loaded_at=0.0, now=10_000.0
        )
        return self.issues

    def state(self, said: dict):
        state = panel_state.PanelState()
        state.apply_report(said)
        return state

    def test_it_names_both_types_and_the_board(self) -> None:
        for profile, board, right in (
            (PROFILE_43, BOARD_480, PROFILE_480),
            (PROFILE_480, BOARD_43, PROFILE_43),
            # What an integration that did not know the panel stored.
            (profiles.T560, BOARD_43, PROFILE_43),
        ):
            with self.subTest(profile=profile.slug, board=board):
                self.issues.clear()
                issues = self.judge(profile, self.state(report(board)))
                self.assertEqual(set(issues), {"panel_board_e"})
                issue = issues["panel_board_e"]
                self.assertEqual(issue["translation_key"], "panel_wrong_board")
                said = issue["translation_placeholders"]
                self.assertEqual(said["name"], "Kitchen")
                self.assertEqual(said["reported_board"], board)
                self.assertEqual(said["device_type"], profile.name)
                self.assertEqual(said["right_type"], right.name)

    def test_a_silent_panel_gets_wording_that_is_true_of_it(self) -> None:
        issues = self.judge(PROFILE_43, self.state(report()))
        self.assertEqual(set(issues), {"panel_board_e"})
        issue = issues["panel_board_e"]
        self.assertEqual(
            issue["translation_key"], "panel_wrong_board_not_named"
        )
        said = issue["translation_placeholders"]
        self.assertEqual(said["firmware"], "0.6.22")
        self.assertEqual(said["right_type"], PROFILE_480.name)

    def test_a_board_nobody_knows_is_not_given_a_type(self) -> None:
        for board in ("some-other-board", 43):
            with self.subTest(board=board):
                issues = self.judge(PROFILE_480, self.state(report(board)))
                self.assertEqual(
                    issues["panel_board_e"]["translation_key"],
                    "panel_wrong_board_unknown",
                )

    def test_a_panel_of_the_right_type_has_none(self) -> None:
        for profile, said in (
            (PROFILE_480, report()),
            (PROFILE_480, report(BOARD_480)),
            (PROFILE_43, report(BOARD_43)),
            (profiles.T560, report()),
        ):
            with self.subTest(profile=profile.slug, said=said):
                self.assertEqual(self.judge(profile, self.state(said)), {})

    def test_it_takes_the_place_of_the_other_issue(self) -> None:
        # Whose remedy is to install an image, and of which board is exactly
        # what is in doubt.
        self.judge(PROFILE_43, self.state(report(BOARD_43, contract=8)))
        self.assertEqual(set(self.issues), {"panel_contract_e"})
        self.judge(PROFILE_43, self.state(report(contract=8)))
        self.assertEqual(set(self.issues), {"panel_board_e"})

    def test_it_ends_with_its_cause(self) -> None:
        self.judge(PROFILE_43, self.state(report()))
        self.assertTrue(self.issues)
        self.judge(PROFILE_43, self.state(report(BOARD_43)))
        self.assertEqual(self.issues, {})

    def test_a_reload_neither_ends_it_nor_starts_it(self) -> None:
        # Nothing has been reported since, so nothing is known yet.
        self.judge(PROFILE_43, self.state(report(BOARD_480)))
        before = dict(self.issues)
        silent = panel_state.PanelState()
        compatibility.async_update_panel_issue(
            None, self.panel(PROFILE_43), silent, loaded_at=0.0, now=1.0
        )
        self.assertEqual(self.issues, before)
        self.issues.clear()
        compatibility.async_update_panel_issue(
            None, self.panel(PROFILE_43), silent, loaded_at=0.0, now=1.0
        )
        self.assertEqual(self.issues, {})

    def test_removing_the_panel_ends_it(self) -> None:
        self.judge(PROFILE_43, self.state(report(BOARD_480)))
        self.issues["panel_contract_e"] = {}
        compatibility.async_clear_panel_issue(None, self.panel(PROFILE_43))
        self.assertEqual(self.issues, {})

    def test_the_link_leads_to_a_section_that_exists(self) -> None:
        page, _, anchor = compatibility.WRONG_BOARD_URL.partition("#")
        document = COMPONENT.parents[1] / page.partition("/blob/main/")[2]
        headings = {
            line.lstrip("# ").lower().replace(" ", "-")
            for line in document.read_text(encoding="utf-8").splitlines()
            if line.startswith("#")
        }
        self.assertIn(anchor, headings)


if __name__ == "__main__":
    unittest.main()
