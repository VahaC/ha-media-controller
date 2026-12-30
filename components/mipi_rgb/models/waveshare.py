from . import RgbDriverChip

# fmt: off
# Upstream's values, less its enable_pin. That pin is EXIO2 of the CH422G,
# which on this board switches the backlight, so the display would claim the
# one line the backlight light has to own alone: the screen timeout is that
# line going low.
RgbDriverChip(
    "ESP32-S3-TOUCH-LCD-4.3",
    initsequence=(),
    width=800,
    height=480,
    pclk_frequency="16MHz",
    reset_pin={"ch422g": None, "number": 3},
    requires={"psram", "ch422g"},
    de_pin=5,
    hsync_pin={"number": 46, "ignore_strapping_warning": True},
    vsync_pin={"number": 3, "ignore_strapping_warning": True},
    pclk_pin=7,
    pclk_inverted=True,
    hsync_front_porch=210,
    hsync_pulse_width=30,
    hsync_back_porch=30,
    vsync_front_porch=4,
    vsync_pulse_width=4,
    vsync_back_porch=4,
    data_pins={
        "red": [1, 2, 42, 41, 40],
        "green": [39, 0, 45, 48, 47, 21],
        "blue": [14, 38, 18, 17, 10],
    },
)
