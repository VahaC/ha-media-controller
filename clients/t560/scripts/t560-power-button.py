#!/usr/bin/python3

"""Handle the physical Power and Home buttons without blocking the GTK app.

The handler also owns DPMS for the motion detector: SIGUSR2 from
t560-motion-detector.py turns the display on and postpones the automatic
screen off while the camera keeps seeing movement.

It is the only owner of the backlight, which is why Home Assistant reaches
the display through it rather than around it. Two processes forcing DPMS
would race over the pointer grab that stops a wake-up tap from reaching the
interface, so t560-panel asks by writing a request file and this handler acts
on it, deletes it, and publishes what the display is actually doing in a
state file the panel reports back. The screen-off timeout arrives the same
way: Home Assistant owns it, the panel caches the payload that carries it,
and this handler re-reads that cache whenever it changes. So does whether the
timeout applies while music plays, and whether music is playing.
"""

import configparser
from concurrent.futures import ThreadPoolExecutor
import ctypes
import json
import math
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import time


KEY_PRESS = 2
KEY_RELEASE = 3
KEY_PRESS_MASK = 1 << 0
KEY_RELEASE_MASK = 1 << 1
BUTTON_PRESS = 4
BUTTON_RELEASE = 5
BUTTON_PRESS_MASK = 1 << 2
BUTTON_RELEASE_MASK = 1 << 3
GRAB_MODE_ASYNC = 1
GRAB_SUCCESS = 0
ANY_MODIFIER = 1 << 15
XF86_POWER_OFF = 0x1008FF2A
XK_HOME = 0xFF50
XF86_HOME_PAGE = 0x1008FF18
DPMS_MODE_ON = 0
DPMS_MODE_OFF = 3
SCREEN_SAVER_RESET = 0
LONG_PRESS_SECONDS = 1.5
POLL_SECONDS = 0.5
TOUCH_GRAB_SECONDS = 3.0
CONFIG_FILE = "~/.config/t560-music-panel/config.ini"
# Written by t560-panel on every change of the Home Assistant configuration.
# It is the raw state document of the panel's config sensor, so the settings
# Home Assistant owns are under attributes.settings.
CACHE_DIR = "~/.cache/t560-music-panel"
LAYOUT_CACHE = f"{CACHE_DIR}/layout.json"
DISPLAY_REQUEST = f"{CACHE_DIR}/display-request.ini"
DISPLAY_STATE = f"{CACHE_DIR}/display-state.ini"
ROTATION_HELPER = "/usr/local/sbin/t560-set-screen-rotation"
XORG_ROTATION_CONFIG = "/etc/X11/xorg.conf.d/90-t560-screen-rotation.conf"
# The panel treats a state file older than three minutes as absent, which is
# how a handler that died stops being believed.
STATE_REWRITE_SECONDS = 30
BACKLIGHT_ROOT = "/sys/class/backlight"
DEFAULT_SCREEN_OFF_SECONDS = 30
MIN_SCREEN_OFF_SECONDS = 5
MAX_SCREEN_OFF_SECONDS = 3600
DEFAULT_MOTION_WAKE_GRACE_SECONDS = 30
MIN_MOTION_WAKE_GRACE_SECONDS = 0
MAX_MOTION_WAKE_GRACE_SECONDS = 600
# The backlight itself changes what the camera sees. Motion is ignored for
# this long after an automatic screen off so that the transition alone cannot
# turn the display back on.
MOTION_SETTLE_SECONDS = 2.0
# What auto_off_verdict answers once the timeout has run out. The last two
# are holds, and their text is what the log says about them.
AUTO_OFF = "off"
HOLD_MUSIC = "while music is playing"
HOLD_MOTION = "while there is motion"


class XKeyEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("x_root", ctypes.c_int),
        ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint),
        ("keycode", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]


class XEvent(ctypes.Union):
    _fields_ = [
        ("type", ctypes.c_int),
        ("xkey", XKeyEvent),
        ("pad", ctypes.c_long * 24),
    ]


class XScreenSaverInfo(ctypes.Structure):
    _fields_ = [
        ("window", ctypes.c_ulong),
        ("state", ctypes.c_int),
        ("kind", ctypes.c_int),
        ("til_or_since", ctypes.c_ulong),
        ("idle", ctypes.c_ulong),
        ("event_mask", ctypes.c_ulong),
    ]


x11 = None
xext = None
xss = None
display = None
root = 0
idle_info = None
pointer_grabbed = False
grab_failure = None
display_off_at = 0.0
display_off_manual = True


def log(message):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}", flush=True)


def clamp_screen_off(seconds):
    """Return a screen-off timeout inside the range this handler accepts."""
    if seconds <= 0:
        return 0
    return min(max(seconds, MIN_SCREEN_OFF_SECONDS), MAX_SCREEN_OFF_SECONDS)


def home_assistant_screen_off(path=LAYOUT_CACHE):
    """Return the timeout Home Assistant set, or None when it set none.

    The cache is the panel's, not this handler's: it is the last configuration
    payload the panel accepted. Reading it rather than keeping a second copy
    means the two processes can never disagree about what Home Assistant said.
    """
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, UnicodeDecodeError, ValueError):
        return None

    if not isinstance(document, dict):
        return None
    attributes = document.get("attributes")
    if not isinstance(attributes, dict):
        return None
    settings = attributes.get("settings")
    if not isinstance(settings, dict):
        return None

    value = settings.get("screen_off_seconds")
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    return clamp_screen_off(value)


def home_assistant_playback(path=LAYOUT_CACHE):
    """Return whether the timeout applies during music, and whether it plays.

    Absent or unusable values read as (True, False), which is what this tablet
    did before either existed: the timeout applies, whatever is playing.
    """
    try:
        document = json.loads(Path(os.path.expanduser(path)).read_text(encoding="utf-8"))
        attributes = document["attributes"]
        playing = attributes.get("player_playing") is True
        chosen = attributes["settings"].get("screen_off_while_playing")
    except (OSError, UnicodeError, ValueError, KeyError, TypeError,
            AttributeError):
        return True, False
    return chosen is not False, playing


def home_assistant_rotation(path=LAYOUT_CACHE):
    """Read an optional supported angle from the accepted configuration cache."""
    try:
        document = json.loads(Path(os.path.expanduser(path)).read_text(encoding="utf-8"))
        value = document["attributes"]["settings"]["screen_rotation"]
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        return None
    return value if type(value) is int and value in (0, 180) else None


def rotation_command(*args):
    """Run a bounded X11 command in the rotation worker, never in GTK."""
    return subprocess.run(
        list(args), env={**os.environ, "DISPLAY": os.environ.get("DISPLAY", ":0")},
        check=True, capture_output=True, text=True, timeout=3,
    ).stdout


def rotation_touchscreens():
    """Resolve direct-touch kernel devices to XInput IDs without fixed names."""
    devices = set()
    for path in Path("/sys/class/input").glob("event*/device"):
        try:
            # INPUT_PROP_DIRECT is bit 1 in the least significant word.
            direct = int((path / "properties").read_text().split()[-1], 16) & 2
            name = (path / "name").read_text().strip()
        except (OSError, ValueError, IndexError):
            continue
        if direct:
            # A touchscreen can expose pointer and keyboard devices with the
            # same name. The type prefix keeps xinput's lookup unambiguous.
            ids = rotation_command(
                "xinput", "list", "--id-only", f"pointer:{name}"
            ).split()
            devices.update(value for value in ids if value.isdecimal())
    return sorted(devices)


def configured_screen_rotation(path=XORG_ROTATION_CONFIG):
    """Return the orientation selected for fbdev at Xorg startup, if managed."""
    try:
        contents = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    match = re.search(r"^# T560 screen rotation: (0|180)$", contents, re.MULTILINE)
    return int(match.group(1)) if match else None


def apply_fbdev_screen_rotation(angle):
    """Write the startup orientation and restart the user's X session."""
    try:
        subprocess.run(
            ["sudo", "-n", ROTATION_HELPER, str(angle)],
            check=True, capture_output=True, text=True, timeout=3,
        )
        log(f"home assistant: screen rotation {angle} degrees; restarting X session")
        subprocess.Popen(
            ["pkill", "-TERM", "-u", str(os.getuid()), "-x", "xinit"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except (OSError, subprocess.SubprocessError) as error:
        detail = getattr(error, "stderr", "") or ""
        detail = detail.strip()
        log("WARNING: fbdev screen rotation failed: " + (detail or str(error)))
        return False


def rotated_touch_matrix(matrix, previous, requested):
    """Compose a half-turn with the existing calibration, without accumulating it."""
    values = [float(value) for value in matrix]
    if len(values) != 9 or not all(math.isfinite(value) for value in values):
        raise ValueError("invalid touchscreen matrix")
    if previous == requested:
        return matrix
    # F * M, where F maps (x, y) to (1-x, 1-y). F is its own inverse.
    values = [values[6 + i] - values[i] for i in range(3)] + [
        values[6 + i] - values[3 + i] for i in range(3)
    ] + values[6:]
    return [format(value, ".9g") for value in values]


def apply_screen_rotation(angle):
    """Rotate one active output and map its touch devices, rolling back failure."""
    if type(angle) is not int or angle not in (0, 180):
        return False
    output = previous = None
    matrices = {}
    requested = "normal" if angle == 0 else "inverted"
    changed = False
    try:
        devices = rotation_touchscreens()
        if not devices:
            raise ValueError("no direct touchscreen found")
        for device in devices:
            state = rotation_command("xinput", "query-state", device)
            if re.search(r"button\[\d+\]=down", state):
                raise ValueError("touchscreen is active")

        configured = configured_screen_rotation()
        if configured is not None:
            if configured == angle:
                return True
            return apply_fbdev_screen_rotation(angle)

        lines = rotation_command("xrandr", "--query").splitlines()
        active = [line for line in lines if re.search(
            r" connected (?:primary )?\d+x\d+\+\d+\+\d+", line)]
        if len(active) != 1:
            raise ValueError("expected exactly one active display")
        line = active[0]
        output = line.split()[0]
        match = re.search(r"\d+x\d+\+\d+\+\d+\s+(normal|left|inverted|right)\b", line)
        previous = match.group(1) if match else "normal"
        if previous not in ("normal", "inverted"):
            raise ValueError("display has an unsupported base orientation")
        for device in devices:
            props = rotation_command("xinput", "list-props", device)
            match = re.search(r"Coordinate Transformation Matrix \(\d+\):\s*([^\n]+)", props)
            if not match:
                raise ValueError("touchscreen has no coordinate transformation matrix")
            matrix = match.group(1).replace(",", " ").split()
            if len(matrix) != 9:
                raise ValueError("invalid touchscreen matrix")
            matrices[device] = matrix
        transformed = {device: rotated_touch_matrix(matrix, previous, requested)
                       for device, matrix in matrices.items()}
        changed = True
        rotation_command("xrandr", "--output", output, "--rotate", requested)
        for device in devices:
            rotation_command("xinput", "set-prop", device,
                             "Coordinate Transformation Matrix", *transformed[device])
        log(f"home assistant: screen rotation {angle} degrees")
        return True
    except (OSError, subprocess.SubprocessError, UnicodeError, ValueError) as error:
        log(f"WARNING: screen rotation failed: {error}")
        if changed:
            try:
                rotation_command("xrandr", "--output", output, "--rotate", previous)
                for device, matrix in matrices.items():
                    rotation_command("xinput", "set-prop", device,
                                     "Coordinate Transformation Matrix", *matrix)
            except (OSError, subprocess.SubprocessError) as rollback_error:
                log(f"ERROR: screen rotation rollback failed: {rollback_error}")
        return False


def config_screen_off(path=CONFIG_FILE):
    """Return the inactivity timeout from config.ini; 0 disables it."""
    parser = configparser.ConfigParser()
    try:
        parser.read(os.path.expanduser(path), encoding="utf-8")
    except (OSError, UnicodeDecodeError, configparser.Error) as error:
        log(f"WARNING: could not read {path}: {error}")
        return DEFAULT_SCREEN_OFF_SECONDS

    value = parser.get("panel", "screen_off_seconds", fallback=None)
    if value is None:
        return DEFAULT_SCREEN_OFF_SECONDS

    try:
        seconds = int(value.strip())
    except ValueError:
        log(f"WARNING: screen_off_seconds is not an integer: {value.strip()!r}")
        return DEFAULT_SCREEN_OFF_SECONDS

    return clamp_screen_off(seconds)


def screen_off_seconds():
    """Return the timeout in force: Home Assistant first, config.ini after.

    config.ini is not an override but a fallback. It is what a tablet uses
    before it has ever reached Home Assistant, and what it falls back to if
    the cache is lost.
    """
    from_home_assistant = home_assistant_screen_off()
    if from_home_assistant is not None:
        return from_home_assistant
    return config_screen_off()


def layout_cache_stamp(path=LAYOUT_CACHE):
    """Return the modification time of the panel's configuration cache.

    The panel rewrites it only when the payload actually changed, so a new
    timestamp is a reliable signal that a setting may have moved.
    """
    try:
        return os.stat(os.path.expanduser(path)).st_mtime
    except OSError:
        return None


def backlight_device(root=BACKLIGHT_ROOT):
    """Return the backlight this session may write, or None.

    Writing the kernel's brightness file usually needs a udev rule granting
    the session user access. Without one the tablet simply reports no
    controllable backlight, and the control in Home Assistant stays
    unavailable rather than silently doing nothing.
    """
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return None

    for name in names:
        directory = os.path.join(root, name)
        brightness = os.path.join(directory, "brightness")
        maximum = os.path.join(directory, "max_brightness")
        if os.access(brightness, os.W_OK) and os.access(maximum, os.R_OK):
            return directory
    return None


def read_backlight_max(directory):
    """Return the raw value that means full brightness, or 0."""
    try:
        with open(os.path.join(directory, "max_brightness"),
                  encoding="utf-8") as handle:
            return max(int(handle.read().strip()), 0)
    except (OSError, ValueError):
        return 0


def read_backlight_percent(directory):
    """Return the current backlight level in percent, or -1."""
    if directory is None:
        return -1
    maximum = read_backlight_max(directory)
    if maximum <= 0:
        return -1
    try:
        with open(os.path.join(directory, "brightness"),
                  encoding="utf-8") as handle:
            raw = int(handle.read().strip())
    except (OSError, ValueError):
        return -1
    return min(max(round(raw * 100 / maximum), 0), 100)


def write_backlight_percent(directory, percent):
    """Set the backlight level; return whether the kernel accepted it."""
    if directory is None:
        return False
    maximum = read_backlight_max(directory)
    if maximum <= 0:
        return False

    percent = min(max(int(percent), 1), 100)
    # Never round down to zero: a backlight at zero is a display that looks
    # broken and cannot be turned back up from the tablet.
    raw = max(round(maximum * percent / 100), 1)
    try:
        with open(os.path.join(directory, "brightness"), "w",
                  encoding="utf-8") as handle:
            handle.write(f"{raw}\n")
    except OSError as error:
        log(f"WARNING: could not set the backlight: {error}")
        return False
    return True


def write_display_state(on, brightness):
    """Publish what the display is doing, for the panel to report onward."""
    path = os.path.expanduser(DISPLAY_STATE)
    temporary = f"{path}.new"
    state = "true" if on else "false"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write("[display]\n")
            handle.write(f"on={state}\n")
            handle.write(f"brightness={brightness}\n")
        os.replace(temporary, path)
    except OSError as error:
        log(f"WARNING: could not publish the display state: {error}")


def take_display_request():
    """Return what the panel asked for, and forget it.

    The request is deleted before it is acted on: one that cannot be carried
    out must not be retried forever, and the state file is what tells Home
    Assistant what really happened.
    """
    path = os.path.expanduser(DISPLAY_REQUEST)
    parser = configparser.ConfigParser()
    try:
        found = parser.read(path, encoding="utf-8")
    except (OSError, UnicodeDecodeError, configparser.Error) as error:
        log(f"WARNING: could not read the display request: {error}")
        found = [path]
        parser = configparser.ConfigParser()
    if not found:
        return None, None

    state = parser.get("display", "state", fallback=None)
    brightness = parser.get("display", "brightness", fallback=None)
    try:
        os.unlink(path)
    except OSError as error:
        log(f"WARNING: could not clear the display request: {error}")

    if state not in ("on", "off"):
        state = None
    try:
        brightness = int(brightness) if brightness is not None else None
    except ValueError:
        brightness = None
    return state, brightness


def motion_wake_grace_seconds(path=CONFIG_FILE):
    """Return how long motion is ignored after a deliberate screen off.

    Without the delay, the person who just pressed Power would immediately be
    detected by the motion daemon and would turn the display back on.
    """
    parser = configparser.ConfigParser()
    try:
        parser.read(os.path.expanduser(path), encoding="utf-8")
    except (OSError, UnicodeDecodeError, configparser.Error) as error:
        log(f"WARNING: could not read {path}: {error}")
        return DEFAULT_MOTION_WAKE_GRACE_SECONDS

    value = parser.get("camera", "motion_wake_grace_seconds", fallback=None)
    if value is None:
        return DEFAULT_MOTION_WAKE_GRACE_SECONDS

    try:
        seconds = int(value.strip())
    except ValueError:
        log("WARNING: motion_wake_grace_seconds is not an integer: "
            f"{value.strip()!r}")
        return DEFAULT_MOTION_WAKE_GRACE_SECONDS

    return min(
        max(seconds, MIN_MOTION_WAKE_GRACE_SECONDS),
        MAX_MOTION_WAKE_GRACE_SECONDS,
    )


def load_x_libraries():
    """Load libX11 and libXext and declare the prototypes used below."""
    global x11, xext

    x11 = ctypes.CDLL("libX11.so.6")
    xext = ctypes.CDLL("libXext.so.6")

    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x11.XKeysymToKeycode.restype = ctypes.c_ubyte
    x11.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
    x11.XGrabKey.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
    ]
    x11.XGrabPointer.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_ulong,
    ]
    x11.XGrabPointer.restype = ctypes.c_int
    x11.XUngrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x11.XPending.argtypes = [ctypes.c_void_p]
    x11.XPending.restype = ctypes.c_int
    x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(XEvent)]
    x11.XConnectionNumber.argtypes = [ctypes.c_void_p]
    x11.XConnectionNumber.restype = ctypes.c_int
    x11.XForceScreenSaver.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XFlush.argtypes = [ctypes.c_void_p]

    xext.DPMSEnable.argtypes = [ctypes.c_void_p]
    xext.DPMSForceLevel.argtypes = [ctypes.c_void_p, ctypes.c_ushort]
    xext.DPMSInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_ushort),
        ctypes.POINTER(ctypes.c_int),
    ]


def enable_idle_detection():
    """Prepare the MIT-SCREEN-SAVER idle timer; return False when unavailable."""
    global xss, idle_info

    try:
        xss = ctypes.CDLL("libXss.so.1")
    except OSError as error:
        log(f"idle: libXss is unavailable ({error})")
        xss = None
        return False

    xss.XScreenSaverQueryExtension.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int),
    ]
    xss.XScreenSaverAllocInfo.argtypes = []
    xss.XScreenSaverAllocInfo.restype = ctypes.POINTER(XScreenSaverInfo)
    xss.XScreenSaverQueryInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(XScreenSaverInfo),
    ]

    event_base = ctypes.c_int(0)
    error_base = ctypes.c_int(0)
    if not xss.XScreenSaverQueryExtension(
        display, ctypes.byref(event_base), ctypes.byref(error_base)
    ):
        log("idle: the X server has no MIT-SCREEN-SAVER extension")
        xss = None
        return False

    idle_info = xss.XScreenSaverAllocInfo()
    if not idle_info:
        log("idle: could not allocate the screen saver info structure")
        xss = None
        return False
    return True


def idle_seconds():
    """Return seconds since the last keyboard or touchscreen input."""
    if not xss.XScreenSaverQueryInfo(display, root, idle_info):
        return 0.0
    return idle_info.contents.idle / 1000.0


def reset_idle_timer():
    """Restart the X server inactivity countdown.

    Without libXss the server applies the screen-off timeout itself, so
    camera motion can only postpone it by resetting the server idle counter.
    """
    x11.XForceScreenSaver(display, SCREEN_SAVER_RESET)
    x11.XFlush(display)


def dpms_level():
    level = ctypes.c_ushort(DPMS_MODE_ON)
    enabled = ctypes.c_int(0)
    if xext.DPMSInfo(display, ctypes.byref(level), ctypes.byref(enabled)):
        return int(level.value)
    return DPMS_MODE_ON


def force_dpms(level):
    xext.DPMSForceLevel(display, level)
    x11.XFlush(display)


def grab_pointer():
    """Keep touch input away from the application while the display is off."""
    global pointer_grabbed, grab_failure

    if pointer_grabbed:
        return

    status = x11.XGrabPointer(
        display,
        root,
        0,
        BUTTON_PRESS_MASK | BUTTON_RELEASE_MASK,
        GRAB_MODE_ASYNC,
        GRAB_MODE_ASYNC,
        0,
        0,
        0,
    )
    x11.XFlush(display)
    if status == GRAB_SUCCESS:
        pointer_grabbed = True
        if grab_failure is not None:
            log("touch: pointer grab recovered")
            grab_failure = None
        return

    if status != grab_failure:
        log(f"WARNING: pointer grab failed with status {status}; "
            "a wake-up tap can reach the application")
        grab_failure = status


def ungrab_pointer():
    """Let touch input reach the application again."""
    global pointer_grabbed

    if not pointer_grabbed:
        return

    x11.XUngrabPointer(display, 0)
    x11.XFlush(display)
    pointer_grabbed = False


def wake_display():
    """Turn the backlight on and dispatch further input normally."""
    force_dpms(DPMS_MODE_ON)
    ungrab_pointer()


def note_display_off(manual):
    """Remember when and why the backlight turned off, for the motion wake."""
    global display_off_at, display_off_manual

    display_off_at = time.monotonic()
    display_off_manual = manual


def motion_wake_delay(manual_grace):
    """Return how long motion stays ignored after the current screen off."""
    return manual_grace if display_off_manual else MOTION_SETTLE_SECONDS


def blank_display(manual=False):
    """Swallow the wake-up tap, then turn the backlight off."""
    grab_pointer()
    force_dpms(DPMS_MODE_OFF)
    note_display_off(manual)


def music_holds(seconds, playing_ago, off_while_playing):
    """Return whether music keeps the timeout from turning the display off.

    `playing_ago` is how long ago music was last playing: 0 while it is, None
    if it has not been. Counting from there rather than asking whether it is
    playing now is what bridges the gap between two tracks, and what gives a
    pause the full timeout.
    """
    return (not off_while_playing and playing_ago is not None
            and playing_ago < seconds)


def auto_off_verdict(seconds, idle, motion_ago, playing_ago,
                     off_while_playing):
    """Decide what the inactivity timeout does to a display that is on.

    Returns None while it has not run out, AUTO_OFF when the display should
    turn off, and otherwise the hold that postpones it. Music is asked first:
    it is the steadier of the two, so movement that comes and goes during an
    album does not write a log line each time.
    """
    if seconds <= 0 or idle < seconds:
        return None
    if music_holds(seconds, playing_ago, off_while_playing):
        return HOLD_MUSIC
    if motion_ago is not None and motion_ago < seconds:
        return HOLD_MOTION
    return AUTO_OFF


def run_xset(arguments):
    subprocess.run(
        ["xset", *arguments],
        env={**os.environ, "DISPLAY": ":0"},
        check=False,
    )


def toggle_desktop():
    result = subprocess.run(
        ["xdotool", "key", "--clearmodifiers", "Super+d"],
        env={**os.environ, "DISPLAY": ":0"},
        check=False,
    )
    if result.returncode:
        log(f"ERROR: desktop toggle failed with exit code {result.returncode}")
        return
    log("home: toggled application and desktop")


def apply_screen_off(seconds, idle_detection):
    """Put a screen-off timeout into force at the X server.

    This handler drives DPMS itself whenever the idle timer is readable,
    which is what lets camera motion postpone the timeout. Without libXss the
    X server applies the timeout on its own instead.
    """
    run_xset(["dpms", "0", "0", str(0 if idle_detection else seconds)])


def describe_auto_off(seconds, idle_detection):
    """Return how the current screen-off timeout is being applied."""
    if seconds == 0:
        return "disabled"
    if idle_detection:
        return f"{seconds}s idle timer"
    return f"{seconds}s X server timeout"


def main():
    global display, root

    load_x_libraries()

    display_name = os.environ.get("DISPLAY", ":0").encode()
    display = x11.XOpenDisplay(display_name)
    if not display:
        log("ERROR: could not open X display")
        sys.exit(1)

    root = x11.XDefaultRootWindow(display)
    keycode = int(x11.XKeysymToKeycode(display, XF86_POWER_OFF))
    if not keycode:
        log("ERROR: XF86PowerOff is not mapped")
        sys.exit(1)

    # Prevent synthetic X autorepeat from looking like multiple short presses.
    run_xset(["-r", str(keycode)])
    for home_keysym in (XK_HOME, XF86_HOME_PAGE):
        home_keycode = int(x11.XKeysymToKeycode(display, home_keysym))
        if home_keycode:
            run_xset(["-r", str(home_keycode)])

    auto_off_seconds = screen_off_seconds()
    motion_grace = motion_wake_grace_seconds()
    idle_detection = auto_off_seconds > 0 and enable_idle_detection()
    apply_screen_off(auto_off_seconds, idle_detection)
    # Home Assistant owns the timeout; the panel caches the payload carrying
    # it, and a new timestamp on that cache is the signal to re-read.
    settings_stamp = layout_cache_stamp()
    off_while_playing, playing = home_assistant_playback()
    # Keep external commands away from the wake-touch and power-button loop.
    rotation_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rotation")
    rotation_future = None
    rotation_applied = configured_screen_rotation()
    rotation_requested = None
    rotation_retry = 0
    requested_rotation = home_assistant_rotation()
    backlight = backlight_device()
    xext.DPMSEnable(display)
    x11.XSelectInput(display, root, KEY_PRESS_MASK | KEY_RELEASE_MASK)
    x11.XGrabKey(
        display,
        keycode,
        ANY_MODIFIER,
        root,
        0,
        GRAB_MODE_ASYNC,
        GRAB_MODE_ASYNC,
    )
    x11.XFlush(display)

    monitor_on = dpms_level() == DPMS_MODE_ON
    if not monitor_on:
        grab_pointer()
        note_display_off(manual=True)
    last_motion = None
    last_playing = None
    # What is postponing the screen off, so that it is logged once.
    hold = None
    grace_logged_at = None
    pressed = False
    press_started = 0.0
    woke_from_off = False
    long_fired = False
    wake_touch = False
    wake_touch_started = 0.0
    next_poll = time.monotonic() + POLL_SECONDS
    connection = x11.XConnectionNumber(display)
    event = XEvent()
    signal_read, signal_write = os.pipe()
    os.set_blocking(signal_read, False)
    os.set_blocking(signal_write, False)
    signal.set_wakeup_fd(signal_write)
    signal.signal(signal.SIGUSR1, lambda _signum, _frame: None)
    # The camera daemon reports motion with SIGUSR2.
    signal.signal(signal.SIGUSR2, lambda _signum, _frame: None)

    # Impossible values, so that the first poll always publishes a state.
    published_on = None
    published_brightness = None
    published_at = 0.0
    auto_off_state = describe_auto_off(auto_off_seconds, idle_detection)
    log(
        f"started: keycode={keycode}, monitor_on={monitor_on}, "
        f"auto screen off={auto_off_state}, "
        f"screen off while playing={off_while_playing}, "
        f"motion wake grace={motion_grace}s, "
        f"backlight={backlight or 'none writable'}"
    )

    while True:
        now = time.monotonic()
        deadlines = [next_poll]
        if pressed and not long_fired:
            deadlines.append(press_started + LONG_PRESS_SECONDS)
        timeout = max(0.0, min(deadlines) - now)
        readable, _, _ = select.select([connection, signal_read], [], [], timeout)

        if signal_read in readable:
            try:
                pending = os.read(signal_read, 4096)
            except BlockingIOError:
                pending = b""

            for _ in range(pending.count(signal.SIGUSR1)):
                if monitor_on:
                    toggle_desktop()
                else:
                    wake_display()
                    monitor_on = True
                    log("home: woke display without toggling desktop")

            if pending.count(signal.SIGUSR2):
                # Motion counts as activity: it wakes the display and, while
                # it continues, postpones the automatic screen off below.
                now = time.monotonic()
                last_motion = now
                if monitor_on:
                    if not idle_detection:
                        reset_idle_timer()
                else:
                    if now - display_off_at >= motion_wake_delay(motion_grace):
                        wake_display()
                        if not idle_detection:
                            # The server timeout has already elapsed; without
                            # this reset it would blank the display again at
                            # once.
                            reset_idle_timer()
                        monitor_on = True
                        log("motion: backlight on")
                    elif grace_logged_at != display_off_at:
                        grace_logged_at = display_off_at
                        log("motion: ignored for "
                            f"{motion_wake_delay(motion_grace):.0f}s after "
                            "the backlight turned off")

        while x11.XPending(display):
            x11.XNextEvent(display, ctypes.byref(event))
            now = time.monotonic()

            if event.type == KEY_PRESS and int(event.xkey.keycode) == keycode:
                if not pressed:
                    woke_from_off = not monitor_on
                    if woke_from_off:
                        wake_display()
                        monitor_on = True
                    pressed = True
                    long_fired = False
                    press_started = now
                    log(f"press: woke_from_off={woke_from_off}")

            elif event.type == KEY_RELEASE and int(event.xkey.keycode) == keycode:
                if pressed:
                    duration = now - press_started
                    if not long_fired:
                        if woke_from_off:
                            wake_display()
                            monitor_on = True
                            log(f"short release ({duration:.2f}s): backlight on")
                        else:
                            blank_display(manual=True)
                            monitor_on = False
                            log(f"short release ({duration:.2f}s): backlight off")
                    else:
                        log(f"long release ({duration:.2f}s)")
                    pressed = False
                    woke_from_off = False

            elif event.type == BUTTON_PRESS and pointer_grabbed:
                wake_touch = True
                wake_touch_started = now
                force_dpms(DPMS_MODE_ON)
                monitor_on = True
                log("touch: woke the display without dispatching the tap")

            elif event.type == BUTTON_RELEASE and pointer_grabbed:
                # The grab is held for the whole touch sequence so that no part
                # of the wake-up tap is replayed to the application.
                wake_touch = False
                ungrab_pointer()

        now = time.monotonic()
        if pressed and not long_fired and now - press_started >= LONG_PRESS_SECONDS:
            wake_display()
            monitor_on = True
            subprocess.Popen(
                ["/home/vahac/.local/bin/t560-power-menu"],
                env={**os.environ, "DISPLAY": ":0"},
                start_new_session=True,
            )
            long_fired = True
            log("long press: opened power menu")

        if now >= next_poll:
            if rotation_future is not None and rotation_future.done():
                succeeded = rotation_future.result()
                if succeeded:
                    rotation_applied = rotation_requested
                rotation_future = None
                rotation_retry = 0 if succeeded else now + 30
            stamp = layout_cache_stamp()
            if stamp != settings_stamp:
                settings_stamp = stamp
                requested_rotation = home_assistant_rotation()
                previous = off_while_playing
                off_while_playing, playing = home_assistant_playback()
                if off_while_playing != previous:
                    log(f"screen off while playing={off_while_playing}")
                requested = screen_off_seconds()
                if requested != auto_off_seconds:
                    auto_off_seconds = requested
                    if auto_off_seconds > 0 and not idle_detection:
                        idle_detection = enable_idle_detection()
                    apply_screen_off(auto_off_seconds, idle_detection)
                    log("auto screen off: " + describe_auto_off(
                        auto_off_seconds, idle_detection))
            if playing:
                last_playing = now

            if (rotation_future is None and requested_rotation is not None
                    and requested_rotation != rotation_applied and now >= rotation_retry
                    and not wake_touch):
                rotation_requested = requested_rotation
                rotation_future = rotation_worker.submit(apply_screen_rotation, requested_rotation)

            # What Home Assistant asked for, through the panel. It is applied
            # here rather than in the panel process so that the pointer grab
            # below still belongs to a single owner.
            state_request, brightness_request = take_display_request()
            if brightness_request is not None:
                if write_backlight_percent(backlight, brightness_request):
                    log(f"home assistant: backlight {brightness_request}%")
            if state_request == "on" and not monitor_on:
                wake_display()
                if not idle_detection:
                    # The server timeout has already elapsed; without this
                    # reset it would blank the display again at once.
                    reset_idle_timer()
                monitor_on = True
                log("home assistant: backlight on")
            elif state_request == "off" and monitor_on:
                blank_display(manual=True)
                monitor_on = False
                log("home assistant: backlight off")

            if not pressed:
                actual_on = dpms_level() == DPMS_MODE_ON
                if actual_on != monitor_on:
                    monitor_on = actual_on
                    if actual_on:
                        # The tap that woke the display may not be dequeued
                        # yet. Keep the grab until its release arrives.
                        if pointer_grabbed and not wake_touch:
                            wake_touch = True
                            wake_touch_started = now
                        log("wake: input turned backlight on")
                    else:
                        note_display_off(manual=True)
                        log("backlight turned off externally")

                playing_ago = (None if last_playing is None
                               else now - last_playing)
                if monitor_on and idle_detection and auto_off_seconds > 0:
                    idle = idle_seconds()
                    motion_ago = (None if last_motion is None
                                  else now - last_motion)
                    verdict = auto_off_verdict(
                        auto_off_seconds, idle, motion_ago, playing_ago,
                        off_while_playing)
                    if verdict == AUTO_OFF:
                        hold = None
                        blank_display()
                        monitor_on = False
                        log(f"idle {idle:.1f}s: backlight off")
                    else:
                        if verdict is not None and verdict != hold:
                            log(f"idle {idle:.1f}s: screen off postponed "
                                f"{verdict}")
                        hold = verdict
                elif monitor_on and auto_off_seconds > 0:
                    # The X server counts here, and restarting its countdown
                    # is the only way to postpone it. Restarted for as long as
                    # music plays, it then runs in full from the last moment
                    # it did. Never on a dark display, which it could light.
                    if music_holds(auto_off_seconds, playing_ago,
                                   off_while_playing):
                        if playing:
                            reset_idle_timer()
                        if hold is None:
                            log(f"screen off postponed {HOLD_MUSIC}")
                        hold = HOLD_MUSIC
                    else:
                        hold = None

                if not monitor_on:
                    grab_pointer()
                elif (not wake_touch or
                      now - wake_touch_started >= TOUCH_GRAB_SECONDS):
                    wake_touch = False
                    ungrab_pointer()

            # The panel reads this and reports it to Home Assistant. It is
            # rewritten on every change and regularly otherwise, because the
            # panel treats a stale file as a handler that is no longer there.
            brightness = read_backlight_percent(backlight)
            if (monitor_on != published_on
                    or brightness != published_brightness
                    or now - published_at >= STATE_REWRITE_SECONDS):
                write_display_state(monitor_on, brightness)
                published_on = monitor_on
                published_brightness = brightness
                published_at = now
            next_poll = now + POLL_SECONDS


if __name__ == "__main__":
    main()
