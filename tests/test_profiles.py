"""Tests for client profiles and room-control capability rules."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import string
import sys
import unittest

MODULE_PATH = (
    Path(__file__).parents[1]
    / "custom_components"
    / "media_controller"
    / "profiles.py"
)
SPEC = importlib.util.spec_from_file_location(
    "media_controller_profiles", MODULE_PATH
)
assert SPEC is not None and SPEC.loader is not None
profiles = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = profiles
SPEC.loader.exec_module(profiles)


class CapabilityTests(unittest.TestCase):
    """Verify what a client is told to draw for a target entity."""

    def test_switch_is_toggle_only(self) -> None:
        capabilities = profiles.normalize_capabilities("switch", {})
        self.assertEqual(capabilities["controls"], ("toggle",))
        self.assertNotIn("min_kelvin", capabilities)

    def test_a_domain_with_no_card_yet_gets_no_controls(self) -> None:
        # `weather` and `sensor` are drawn as readings rather than controls,
        # so they keep the empty list even with their blocks; `media_player`
        # is a group no longer offered and stands for any domain that reaches
        # this rule by accident. All must produce no controls rather than a
        # toggle nothing honours.
        for domain in ("media_player", "weather", "sensor"):
            with self.subTest(domain=domain):
                self.assertEqual(
                    profiles.normalize_capabilities(domain, {})["controls"],
                    (),
                )

    def test_sensor_is_a_reading_not_a_control(self) -> None:
        # No attribute a sensor reports — neither its unit nor its device
        # class — is a capability a card could act on, so none of it may
        # leak into the payload beside the empty control list.
        capabilities = profiles.normalize_capabilities(
            "sensor",
            {"unit_of_measurement": "°C", "device_class": "temperature"},
        )
        self.assertEqual(capabilities["controls"], ())
        for key in (
            "min_kelvin",
            "max_kelvin",
            "min_temp",
            "max_temp",
            "target_temp_step",
        ):
            with self.subTest(key=key):
                self.assertNotIn(key, capabilities)

    def test_the_drawable_domains_are_named(self) -> None:
        # Contract version 7 added climate and cover to the two original
        # actionable domains; `fan` joined later without moving the version,
        # the same way its group did. Weather and sensors are read-only
        # blocks and stay out.
        self.assertEqual(
            profiles.CARD_DOMAINS,
            ("light", "switch", "climate", "cover", "fan"),
        )

    def test_a_cover_that_opens_closes_stops_and_positions(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "cover", {"supported_features": 1 | 2 | 4 | 8}
        )
        self.assertEqual(
            capabilities["controls"], ("toggle", "position", "stop")
        )
        # A position is a percentage, so a cover sends no bounds of its own.
        self.assertNotIn("min_temp", capabilities)
        self.assertNotIn("min_kelvin", capabilities)

    def test_a_cover_that_only_opens_cannot_toggle(self) -> None:
        # `cover.toggle` decides between opening and closing from the state,
        # so a cover that cannot do both would be given a control that works
        # once and then refuses.
        capabilities = profiles.normalize_capabilities(
            "cover", {"supported_features": 1}
        )
        self.assertEqual(capabilities["controls"], ())

    def test_a_cover_without_stop_or_position_only_toggles(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "cover", {"supported_features": 1 | 2}
        )
        self.assertEqual(capabilities["controls"], ("toggle",))

    def test_a_cover_that_reports_no_features_has_no_controls(self) -> None:
        for attributes in ({}, {"supported_features": None}):
            with self.subTest(attributes=attributes):
                self.assertEqual(
                    profiles.normalize_capabilities("cover", attributes)[
                        "controls"
                    ],
                    (),
                )

    def test_a_position_only_cover_keeps_its_slider(self) -> None:
        # An awning that reports SET_POSITION and neither open nor close is
        # unusual, but the slider is still the whole of what it can do.
        capabilities = profiles.normalize_capabilities(
            "cover", {"supported_features": 4}
        )
        self.assertEqual(capabilities["controls"], ("position",))

    def test_a_fan_with_a_speed_toggles_and_sweeps_it(self) -> None:
        # SET_SPEED is bit 1. A fan that has it gets both controls, and the
        # speed sits after the toggle in canonical order.
        capabilities = profiles.normalize_capabilities(
            "fan", {"supported_features": 1}
        )
        self.assertEqual(
            capabilities["controls"], ("toggle", "percentage")
        )

    def test_a_toggle_only_fan_gets_no_speed_control(self) -> None:
        # The case that matters: a fan exposed as a switch until now toggled
        # with no slider, and a native fan that reports no SET_SPEED must go
        # on doing exactly that rather than gain a control that moves nothing.
        for attributes in (
            {},
            None,
            {"supported_features": 0},
            {"supported_features": None},
            {"supported_features": "nonsense"},
            {"supported_features": 2 | 8},  # oscillate + direction, no speed
        ):
            with self.subTest(attributes=attributes):
                self.assertEqual(
                    profiles.normalize_capabilities("fan", attributes)[
                        "controls"
                    ],
                    ("toggle",),
                )

    def test_a_fan_reports_its_speed_step_when_it_has_rungs(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "fan", {"supported_features": 1, "percentage_step": 33}
        )
        self.assertEqual(capabilities["percentage_step"], 33)

    def test_a_fan_speed_step_is_a_whole_percent_in_range(self) -> None:
        # Home Assistant derives it from the speed count, so a real one is
        # 1..100. A fractional value is rounded; anything outside the range
        # or not a number at all is no step, and the sweep falls back to 1%.
        self.assertEqual(
            profiles.normalize_capabilities(
                "fan", {"supported_features": 1, "percentage_step": 33.4}
            )["percentage_step"],
            33,
        )
        for value in (0, -5, 150, "None", True, float("nan"), None):
            with self.subTest(value=value):
                self.assertNotIn(
                    "percentage_step",
                    profiles.normalize_capabilities(
                        "fan",
                        {"supported_features": 1, "percentage_step": value},
                    ),
                )

    def test_a_fan_step_never_travels_without_the_control(self) -> None:
        # A step beside a fan that reports no SET_SPEED would be metadata for
        # a control that is not there, the way a setpoint bound would be.
        capabilities = profiles.normalize_capabilities(
            "fan", {"supported_features": 0, "percentage_step": 33}
        )
        self.assertEqual(list(capabilities), ["controls"])

    def test_a_future_fan_control_is_ignored_not_mishandled(self) -> None:
        # Preset modes, oscillation and direction set higher bits. A fan that
        # supports them alongside a speed resolves exactly as if they were
        # absent, and one that supports only them is a plain toggle.
        capabilities = profiles.normalize_capabilities(
            "fan", {"supported_features": 1 | 2 | 4 | 8 | 16}
        )
        self.assertEqual(capabilities["controls"], ("toggle", "percentage"))

    def test_onoff_light_has_no_brightness(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "light", {"supported_color_modes": ["onoff"]}
        )
        self.assertEqual(capabilities["controls"], ("toggle",))

    def test_unknown_colour_mode_has_no_brightness(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "light", {"supported_color_modes": ["unknown"]}
        )
        self.assertEqual(capabilities["controls"], ("toggle",))

    def test_missing_attributes_degrade_to_toggle(self) -> None:
        self.assertEqual(
            profiles.normalize_capabilities("light", None)["controls"],
            ("toggle",),
        )

    def test_brightness_light(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "light", {"supported_color_modes": ["brightness"]}
        )
        self.assertEqual(capabilities["controls"], ("toggle", "brightness"))

    def test_any_colour_mode_implies_brightness(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "light", {"supported_color_modes": ["hs", "rgbww"]}
        )
        self.assertEqual(capabilities["controls"], ("toggle", "brightness"))

    def test_colour_temperature_light_reports_bounds(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "light",
            {
                "supported_color_modes": ["color_temp"],
                "min_color_temp_kelvin": 2202,
                "max_color_temp_kelvin": 4000,
            },
        )
        self.assertEqual(
            capabilities["controls"], ("toggle", "brightness", "color_temp")
        )
        self.assertEqual(capabilities["min_kelvin"], 2202)
        self.assertEqual(capabilities["max_kelvin"], 4000)

    def test_colour_temperature_bounds_fall_back(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "light", {"supported_color_modes": ["color_temp"]}
        )
        self.assertEqual(capabilities["min_kelvin"], 2000)
        self.assertEqual(capabilities["max_kelvin"], 6535)

    def test_single_colour_mode_as_string(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "light", {"supported_color_modes": "brightness"}
        )
        self.assertEqual(capabilities["controls"], ("toggle", "brightness"))

    def test_light_group_brightness_attribute_is_a_fallback(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "light", {"brightness": 180}
        )
        self.assertEqual(capabilities["controls"], ("toggle", "brightness"))

    def test_light_group_colour_temperature_attribute_is_a_fallback(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "light", {"color_temp_kelvin": 3000}
        )
        self.assertEqual(
            capabilities["controls"], ("toggle", "brightness", "color_temp")
        )

    def test_removed_mired_attribute_does_not_add_colour_temperature(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "light", {"color_temp": 333}
        )
        self.assertEqual(capabilities["controls"], ("toggle",))

    def test_capability_signature_ignores_power_state_attributes(self) -> None:
        self.assertEqual(
            profiles.capability_signature(
                {"supported_color_modes": ["brightness"], "brightness": 180}
            ),
            profiles.capability_signature(
                {"supported_color_modes": ["brightness"], "brightness": 100}
            ),
        )

    def test_capability_signature_detects_new_group_capabilities(self) -> None:
        self.assertNotEqual(
            profiles.capability_signature({"supported_color_modes": ["onoff"]}),
            profiles.capability_signature(
                {"supported_color_modes": ["brightness", "color_temp"]}
            ),
        )

    def test_light_group_attributes_override_onoff_only_modes(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "light",
            {
                "supported_color_modes": ["onoff"],
                "brightness": 180,
                "color_temp_kelvin": 3000,
            },
        )
        self.assertEqual(
            capabilities["controls"], ("toggle", "brightness", "color_temp")
        )


class ClimateTests(unittest.TestCase):
    """Contract version 7: what a thermostat is told it can be asked to do."""

    HEAT_COOL = {
        "hvac_modes": ["off", "heat", "cool"],
        "supported_features": 1 | 16,
        "min_temp": 16,
        "max_temp": 30,
        "target_temp_step": 0.5,
    }

    def test_a_thermostat_that_can_be_turned_off_and_set(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "climate", self.HEAT_COOL
        )
        self.assertEqual(
            capabilities["controls"], ("toggle", "target_temperature")
        )
        self.assertEqual(capabilities["min_temp"], 16.0)
        self.assertEqual(capabilities["max_temp"], 30.0)
        self.assertEqual(capabilities["target_temp_step"], 0.5)

    def test_off_in_the_modes_is_what_toggle_is_claimed_on(self) -> None:
        # Many integrations never set the TURN_ON/TURN_OFF feature bits and
        # list `off` instead, which is what climate.turn_off acts on.
        capabilities = profiles.normalize_capabilities(
            "climate", {"hvac_modes": ["off", "heat"], "supported_features": 0}
        )
        self.assertEqual(capabilities["controls"], ("toggle",))

    def test_the_explicit_feature_bits_also_claim_toggle(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "climate", {"hvac_modes": ["heat"], "supported_features": 128 | 256}
        )
        self.assertEqual(capabilities["controls"], ("toggle",))

    def test_a_thermostat_that_cannot_be_turned_off_gets_no_toggle(
        self,
    ) -> None:
        capabilities = profiles.normalize_capabilities(
            "climate", {"hvac_modes": ["heat"], "supported_features": 1}
        )
        self.assertEqual(capabilities["controls"], ("target_temperature",))

    def test_a_high_and_low_pair_is_not_a_setpoint(self) -> None:
        # TARGET_TEMPERATURE_RANGE alone has no single number a card could
        # move, and writing the wrong field would be worse than drawing none.
        capabilities = profiles.normalize_capabilities(
            "climate", {"hvac_modes": ["off", "heat"], "supported_features": 2}
        )
        self.assertEqual(capabilities["controls"], ("toggle",))
        self.assertNotIn("min_temp", capabilities)

    def test_a_thermostat_with_neither_gets_nothing(self) -> None:
        capabilities = profiles.normalize_capabilities("climate", {})
        self.assertEqual(capabilities["controls"], ())
        self.assertNotIn("min_temp", capabilities)

    def test_bounds_fall_back_when_the_entity_reports_none(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "climate", {"hvac_modes": ["off"], "supported_features": 1}
        )
        self.assertEqual(capabilities["min_temp"], 7.0)
        self.assertEqual(capabilities["max_temp"], 35.0)
        self.assertEqual(capabilities["target_temp_step"], 0.5)

    def test_an_inverted_range_falls_back(self) -> None:
        capabilities = profiles.normalize_capabilities(
            "climate",
            {
                "hvac_modes": ["off"],
                "supported_features": 1,
                "min_temp": 30,
                "max_temp": 16,
                "target_temp_step": 0,
            },
        )
        self.assertEqual(capabilities["min_temp"], 7.0)
        self.assertEqual(capabilities["max_temp"], 35.0)
        self.assertEqual(capabilities["target_temp_step"], 0.5)

    def test_the_bounds_carry_no_unit(self) -> None:
        # A house configured in Fahrenheit reports 45 to 95 and the
        # integration converts nothing: the payload names no unit at all.
        capabilities = profiles.normalize_capabilities(
            "climate",
            {
                "hvac_modes": ["off"],
                "supported_features": 1,
                "min_temp": 45,
                "max_temp": 95,
                "target_temp_step": 1,
            },
        )
        self.assertEqual(capabilities["min_temp"], 45.0)
        self.assertEqual(capabilities["max_temp"], 95.0)

    def test_an_unusable_feature_value_is_no_features(self) -> None:
        for value in (None, "many", True):
            with self.subTest(value=value):
                capabilities = profiles.normalize_capabilities(
                    "climate", {"supported_features": value}
                )
                self.assertEqual(capabilities["controls"], ())

    def test_the_setpoint_is_last_in_the_canonical_order(self) -> None:
        self.assertEqual(
            profiles.order_controls(
                ["target_temperature", "toggle", "brightness"]
            ),
            ("toggle", "brightness", "target_temperature"),
        )

    def test_both_panels_draw_a_thermostat(self) -> None:
        for profile in profiles.PANEL_PROFILES:
            with self.subTest(profile=profile.slug):
                self.assertEqual(
                    profiles.limit_controls(
                        ("toggle", "target_temperature"), profile
                    ),
                    ("toggle", "target_temperature"),
                )

    def test_a_source_draws_no_thermostat_because_it_draws_nothing(
        self,
    ) -> None:
        self.assertEqual(
            profiles.limit_controls(
                ("toggle", "target_temperature"), profiles.SOURCE
            ),
            (),
        )

    def test_the_signature_ignores_a_room_that_warms_up(self) -> None:
        # A thermostat's own numbers move all day. Folding them in would
        # rebuild the payload of every panel in the house every few minutes.
        warm = dict(self.HEAT_COOL, current_temperature=21.5, temperature=22)
        warmer = dict(self.HEAT_COOL, current_temperature=23.0, temperature=24)
        self.assertEqual(
            profiles.capability_signature(warm),
            profiles.capability_signature(warmer),
        )

    def test_the_signature_notices_a_new_capability(self) -> None:
        self.assertNotEqual(
            profiles.capability_signature(self.HEAT_COOL),
            profiles.capability_signature(
                dict(self.HEAT_COOL, supported_features=1 | 16 | 2)
            ),
        )

    def test_the_signature_notices_new_bounds(self) -> None:
        self.assertNotEqual(
            profiles.capability_signature(self.HEAT_COOL),
            profiles.capability_signature(dict(self.HEAT_COOL, max_temp=28)),
        )

    def test_the_signature_notices_a_mode_appearing(self) -> None:
        self.assertNotEqual(
            profiles.capability_signature(self.HEAT_COOL),
            profiles.capability_signature(
                dict(self.HEAT_COOL, hvac_modes=["heat", "cool"])
            ),
        )


class ProfileTests(unittest.TestCase):
    """Verify what each client is allowed to draw."""

    def test_no_profile_has_slots_of_any_kind(self) -> None:
        # Contract version 9 removed them along with the classic firmware.
        # A profile that grew a `slots` field again would be that firmware
        # coming back, so this checks the attribute is absent rather than
        # empty.
        for name in ("SlotSpec", "ESP32_S3", "CONTROLLER_PROFILE"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(profiles, name))
        for profile in profiles.PROFILES.values():
            with self.subTest(profile=profile.slug):
                self.assertFalse(hasattr(profile, "slots"))
                self.assertFalse(hasattr(profile, "slot_count"))
                self.assertFalse(hasattr(profile, "spec"))

    def test_paired_esp32_dims_every_registry_element_but_drops_colour_temp(
        self,
    ) -> None:
        # The firmware has buttons and a brightness long-press, and no
        # control to set a colour temperature with. The ceiling is the
        # profile's now that there are no per-slot specifications.
        controls = profiles.limit_controls(
            ("toggle", "brightness", "color_temp"),
            profiles.ESP32_S3_PANEL,
        )
        self.assertEqual(controls, ("toggle", "brightness"))

    def test_paired_esp32_now_draws_a_cover_in_full(self) -> None:
        # `position` and `stop` were stripped by this profile until the
        # firmware had a card for them. They cost the two gestures a blind
        # does not otherwise spend: the long press, which has no brightness
        # or setpoint to sweep on a cover, and the tap, which is free while
        # the blind is travelling.
        controls = profiles.limit_controls(
            ("toggle", "position", "stop"),
            profiles.ESP32_S3_PANEL,
        )
        self.assertEqual(controls, ("toggle", "position", "stop"))

    def test_the_colour_temperature_gesture_is_still_the_one_that_is_spent(
        self,
    ) -> None:
        # A cover's two controls arriving does not mean the ceiling stopped
        # being a ceiling: colour temperature would need the long press a
        # lamp already spends on brightness, and there is still no third
        # gesture to give it.
        self.assertNotIn("color_temp", profiles.ESP32_S3_PANEL.controls)
        self.assertEqual(
            profiles.limit_controls(
                ("toggle", "brightness", "color_temp"),
                profiles.ESP32_S3_PANEL,
            ),
            ("toggle", "brightness"),
        )

    def test_both_panels_draw_every_control_a_cover_can_carry(self) -> None:
        for profile in profiles.PANEL_PROFILES:
            with self.subTest(profile=profile.slug):
                self.assertEqual(
                    profiles.limit_controls(
                        ("toggle", "position", "stop"), profile
                    ),
                    ("toggle", "position", "stop"),
                )

    def test_both_panels_draw_a_fan_toggle_and_its_speed(self) -> None:
        # A fan spends the same two gestures a light does: a tap toggles it
        # and the long press sweeps its speed. Neither panel strips either.
        for profile in profiles.PANEL_PROFILES:
            with self.subTest(profile=profile.slug):
                self.assertEqual(
                    profiles.limit_controls(
                        ("toggle", "percentage"), profile
                    ),
                    ("toggle", "percentage"),
                )

    def test_a_source_is_a_profile_but_not_a_panel(self) -> None:
        self.assertIn(profiles.ESP32_S3_PANEL, profiles.PANEL_PROFILES)
        self.assertNotIn(profiles.SOURCE, profiles.PANEL_PROFILES)
        self.assertIs(profiles.PROFILES["source"], profiles.SOURCE)
        self.assertIs(
            profiles.panel_profile("esp32_s3_panel"),
            profiles.ESP32_S3_PANEL,
        )

    def test_the_43_inch_board_draws_what_the_square_one_does(self) -> None:
        # The same firmware on another display: what a person can do with a
        # card does not change with its size.
        square = profiles.ESP32_S3_PANEL
        wide = profiles.ESP32_S3_PANEL_43
        for name in (
            "skins",
            "rotations",
            "controls",
            "update_kind",
            "has_theme",
            "reports_diagnostics",
            "accepts_push",
            "screen_off_while_playing",
        ):
            with self.subTest(field=name):
                self.assertEqual(getattr(wide, name), getattr(square, name))

    def test_what_the_43_inch_board_has_of_its_own(self) -> None:
        profile = profiles.ESP32_S3_PANEL_43
        self.assertEqual(profile.slug, "esp32_s3_panel_43")
        self.assertEqual(profile.name, 'ESP32-S3 panel 4.3"')
        self.assertEqual(profile.board, "waveshare-s3-touch-lcd-4.3")
        self.assertEqual(profile.entity_limit, 60)
        self.assertFalse(profile.can_dim)
        self.assertFalse(profile.esphome_package)

    def test_the_two_older_panels_are_what_they_were(self) -> None:
        square = profiles.ESP32_S3_PANEL
        self.assertEqual(square.slug, "esp32_s3_panel")
        self.assertEqual(square.board, "esp32-s3-4848s040")
        self.assertTrue(square.can_dim)
        self.assertTrue(square.esphome_package)
        self.assertTrue(profiles.T560.can_dim)
        self.assertEqual(profiles.T560.board, "")

    def test_the_43_inch_slug_resolves(self) -> None:
        self.assertIn(profiles.ESP32_S3_PANEL_43, profiles.PANEL_PROFILES)
        self.assertIs(
            profiles.panel_profile("esp32_s3_panel_43"),
            profiles.ESP32_S3_PANEL_43,
        )

    def test_a_board_belongs_to_one_profile(self) -> None:
        # Exactly the clients updated from Home Assistant have one, and two
        # sharing one would be offered each other's firmware.
        for profile in profiles.PROFILES.values():
            with self.subTest(profile=profile.slug):
                self.assertEqual(
                    bool(profile.board),
                    profile in profiles.PANEL_PROFILES
                    and profile.update_kind == profiles.UPDATE_KIND_FIRMWARE,
                )
        self.assertEqual(
            profiles.FIRMWARE_BOARDS,
            ("esp32-s3-4848s040", "waveshare-s3-touch-lcd-4.3"),
        )

    def test_a_reported_board_leads_to_its_profile(self) -> None:
        for profile in (profiles.ESP32_S3_PANEL, profiles.ESP32_S3_PANEL_43):
            self.assertIs(profiles.profile_for_board(profile.board), profile)
        # A tablet has no board, so naming none must not lead to it.
        for board in ("", "some-other-board"):
            self.assertIsNone(profiles.profile_for_board(board))

    def test_the_boards_are_the_ones_the_index_is_read_for(self) -> None:
        # The slug of the 480x480 board is written in both modules, because
        # neither imports the other.
        source = MODULE_PATH.with_name("firmware_release.py").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            f'TOP_LEVEL_BOARD = "{profiles.ESP32_S3_PANEL.board}"', source
        )

    def test_t560_keeps_the_full_control_set(self) -> None:
        self.assertEqual(profiles.T560.entity_limit, 100)
        controls = profiles.limit_controls(
            ("toggle", "brightness", "color_temp"), profiles.T560
        )
        self.assertEqual(controls, ("toggle", "brightness", "color_temp"))

    def test_no_profile_offers_a_control_that_is_not_in_the_vocabulary(
        self,
    ) -> None:
        """The closed list of docs/CONTRACT.md, in code."""
        for profile in profiles.PROFILES.values():
            with self.subTest(profile=profile.slug):
                self.assertTrue(
                    set(profile.controls) <= set(profiles.CONTROL_ORDER)
                )

    def test_only_a_panel_has_a_registry(self) -> None:
        self.assertFalse(profiles.SOURCE.has_registry)
        self.assertEqual(profiles.SOURCE.entity_limit, 0)
        for profile in profiles.PANEL_PROFILES:
            with self.subTest(profile=profile.slug):
                self.assertTrue(profile.has_registry)

    def test_the_two_panel_limits_differ(self) -> None:
        # A tablet caches the payload to a file; an ESP32 parses it on the
        # device with no JSON library. The numbers answer different questions.
        self.assertEqual(profiles.T560.entity_limit, 100)
        self.assertEqual(profiles.ESP32_S3_PANEL.entity_limit, 64)

    def test_controls_are_ordered_canonically(self) -> None:
        self.assertEqual(
            profiles.order_controls(["color_temp", "toggle", "toggle"]),
            ("toggle", "color_temp"),
        )

    def test_panel_profile_falls_back(self) -> None:
        self.assertIs(profiles.panel_profile(None), profiles.T560)
        # A slug that names something real but not a panel: the source, and
        # the classic controller profile that no longer exists at all.
        self.assertIs(profiles.panel_profile("source"), profiles.T560)
        self.assertIs(profiles.panel_profile("esp32_s3"), profiles.T560)
        self.assertIs(profiles.panel_profile("t560"), profiles.T560)
        # And one from an integration newer than this one.
        self.assertIs(profiles.panel_profile("esp32_s3_panel_9"), profiles.T560)


if __name__ == "__main__":
    unittest.main()


class SkinTests(unittest.TestCase):
    """Every client offers its own layouts, and only its own."""

    def test_something_that_draws_nothing_offers_no_skins(self) -> None:
        # A source is not a client: it applies nothing at runtime and is
        # never sent a settings block at all.
        self.assertEqual(profiles.SOURCE.skins, ())

    def test_each_panel_offers_its_own_layouts(self) -> None:
        self.assertEqual(profiles.T560.skins, ("modern", "cassette"))
        self.assertEqual(
            profiles.ESP32_S3_PANEL.skins,
            ("classic", "minimal_ring", "cover_card"),
        )

    def test_each_panel_offers_only_supported_screen_rotations(self) -> None:
        self.assertEqual(profiles.T560.rotations, (0, 180))
        self.assertEqual(profiles.ESP32_S3_PANEL.rotations, (0, 90, 180, 270))
        self.assertEqual(profiles.SOURCE.rotations, ())

    def test_what_each_panel_does_during_playback_on_its_own(self) -> None:
        # What the firmware and the tablet's button handler do while the
        # payload carries no choice. The switch only repeats it.
        self.assertTrue(profiles.T560.screen_off_while_playing)
        self.assertFalse(profiles.ESP32_S3_PANEL.screen_off_while_playing)
        self.assertFalse(profiles.ESP32_S3_PANEL_43.screen_off_while_playing)

    def test_a_client_does_not_know_another_client_s_layouts(self) -> None:
        self.assertTrue(profiles.T560.knows_skin("cassette"))
        self.assertFalse(profiles.T560.knows_skin("cover_card"))
        self.assertTrue(profiles.ESP32_S3_PANEL.knows_skin("cover_card"))
        self.assertFalse(profiles.ESP32_S3_PANEL.knows_skin("cassette"))

    def test_the_first_layout_is_the_one_a_client_starts_from(self) -> None:
        for profile in profiles.PANEL_PROFILES:
            with self.subTest(profile=profile.slug):
                self.assertTrue(profile.skins)
                self.assertTrue(profile.knows_skin(profile.skins[0]))


class UpdateKindTests(unittest.TestCase):
    """Verify that every panel can be told how to bring itself up to date."""

    ISSUES = ("panel_contract_outdated", "panel_never_reported")

    def _strings(self, name: str = "strings.json") -> dict:
        path = (
            Path(__file__).parents[1]
            / "custom_components"
            / "media_controller"
            / name
        )
        return json.loads(path.read_text(encoding="utf-8"))["issues"]

    def test_the_two_panels_are_updated_differently(self) -> None:
        # A tablet is rebuilt and copied over SSH; an ESP32 is reflashed.
        self.assertEqual(
            profiles.T560.update_kind, profiles.UPDATE_KIND_TABLET
        )
        self.assertEqual(
            profiles.ESP32_S3_PANEL.update_kind,
            profiles.UPDATE_KIND_FIRMWARE,
        )

    def test_every_panel_has_both_repair_texts(self) -> None:
        """A new profile must not leave a raw translation key on screen."""
        for name in ("strings.json", "translations/en.json"):
            issues = self._strings(name)
            for profile in profiles.PANEL_PROFILES:
                for issue in self.ISSUES:
                    key = f"{issue}_{profile.issue_kind}"
                    with self.subTest(file=name, key=key):
                        self.assertIn(key, issues)
                        self.assertTrue(issues[key]["title"])
                        self.assertTrue(issues[key]["description"])

    def test_the_older_panels_keep_their_wording(self) -> None:
        self.assertEqual(profiles.T560.issue_kind, "tablet")
        self.assertEqual(profiles.ESP32_S3_PANEL.issue_kind, "firmware")

    def test_only_a_board_with_a_package_is_sent_to_esphome(self) -> None:
        issues = self._strings()
        for profile in (profiles.ESP32_S3_PANEL, profiles.ESP32_S3_PANEL_43):
            for issue in self.ISSUES:
                text = issues[f"{issue}_{profile.issue_kind}"]["description"]
                with self.subTest(profile=profile.slug, issue=issue):
                    self.assertEqual(
                        "esphome" in text.lower(), profile.esphome_package
                    )
                    self.assertIn("{installer_url}", text)

    def test_the_repair_texts_use_only_offered_placeholders(self) -> None:
        # Every one of these is passed by async_update_panel_issue in
        # compatibility.py. `installer_url` is there because Home Assistant
        # refuses a literal address in a translation value; see
        # tests/test_translation_urls.py.
        offered = {
            "name",
            "panel_contract",
            "integration_contract",
            "installer_url",
        }
        # And these by the issue of a panel added as the wrong device type.
        offered_by_the_board_issue = {
            "name",
            "device_type",
            "reported_board",
            "firmware",
            "right_type",
        }
        for key, issue in self._strings().items():
            with self.subTest(key=key):
                used = set(
                    field
                    for text in (issue["title"], issue["description"])
                    for _, field, _, _ in string.Formatter().parse(text)
                    if field
                )
                allowed = (
                    offered_by_the_board_issue
                    if key.startswith("panel_wrong_board")
                    else offered
                )
                self.assertTrue(used <= allowed, used - allowed)

    def test_the_wrong_board_texts_name_what_the_owner_needs(self) -> None:
        needed = {
            "panel_wrong_board": {
                "device_type", "reported_board", "right_type",
            },
            "panel_wrong_board_not_named": {
                "device_type", "firmware", "right_type",
            },
            "panel_wrong_board_unknown": {"device_type", "reported_board"},
        }
        strings = self._strings()
        translated = self._strings("translations/en.json")
        for key, names in needed.items():
            with self.subTest(key=key):
                self.assertEqual(strings[key], translated[key])
                self.assertIn("{name}", strings[key]["title"])
                for name in names:
                    self.assertIn(f"{{{name}}}", strings[key]["description"])
