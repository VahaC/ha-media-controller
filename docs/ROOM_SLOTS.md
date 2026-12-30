# The room registry

Specification for moving room-control configuration out of client files and
into Home Assistant. It implements [ROADMAP.md](ROADMAP.md) item 1.

Status: **current, and the registry is now the only shape.**

It got here in three steps, and the middle one is why this file is called what
it is. Integration `0.7.x` configured room controls in each client's own file.
Integration `0.8.2` and firmware `0.8.0` moved them into Home Assistant as four
numbered **slots**, each backed by a proxy entity, because the firmware of the
day resolved entity IDs while compiling and a proxy was the only stable name it
could be flashed against. Contract version 6 replaced a panel's slots with an
unbounded **entity registry** addressing real entities, and contract version 9
removed the last slots along with the classic firmware that read them.

So: **there are no slots and no proxy entities anywhere.** The sections below
that describe them are kept as history, marked as such, because the reasoning
is why the registry is shaped the way it is — and because an installation
upgrading from an old version still has proxy rows to clean up.

What is still out of scope here is moving the tablet-local settings —
`[panel]` and `[camera]` — into Home Assistant; see
[Still on the tablet](#still-on-the-tablet).

Contract version: **9**. The payload is in [CONTRACT.md](CONTRACT.md), under
**Registry entries**. Version 6 introduced the registry, version 7 wrote the
first of the cards it was waiting for, and version 9 deleted `slots`.

## Goal

Adding a client device asks which device it is and then asks which entities it
should draw, without editing a file on the device. It gets a list grouped by
domain that it can add to and remove from freely, and it then draws the
controls the entity actually supports — a dimmable lamp gets a brightness
control, a plug gets a toggle.

## Decisions

These are settled. They are recorded here because several of them constrain
everything below.

| # | Decision | Consequence |
| --- | --- | --- |
| 1 | Every client addresses the **real entity** | Rewritten in version 6 and again in version 9 — see below |
| 2 | Client profiles are a **static registry** in the integration | A new client type is a code change, not a UI action |
| 3 | A client device is a config entry of its own | Superseded: it is, since panels arrived. A source now carries only the player it is bound to |
| 4 | Room controls are an **unbounded registry grouped by domain** | Rewritten in version 6; version 9 made it the only shape — see below |
| 5 | Every element has a stored label; empty falls back to `friendly_name` | The form stopped asking for one — a tile is named as Home Assistant names the entity |
| 6 | The registry accepts **seven groups**; `light`, `switch`, `fan`, `climate` and `cover` have cards, `weather` and `sensor` are readings | Rewritten in version 6, extended one group at a time from version 7 — `fan` was the last, added after version 9 without moving it — see below |
| 7 | The integration **normalizes capabilities** | Clients render from a plain list and never parse `supported_color_modes` |
| 8 | Legacy **entity IDs** are preserved | Superseded in version 9: the proxies they named are deleted, along with the firmware that was flashed against them |

### Decision 1, rewritten twice: there are no proxies

The original decision said every client addresses a proxy, and it made a slot's
domain permanent because of it. That was right while every client had its room
controls flashed against it.

Contract version 6 ended it for **panels**. The tablet and the paired firmware
both read entity IDs out of the config sensor at runtime, so a proxy bought
them nothing but an extra Home Assistant entity — and a registry with no upper
bound would have meant an unbounded number of them, up to 100 per tablet, for
no gain at all. A panel is handed the real entity and calls the ordinary
service for its domain.

Contract version 9 ended it everywhere, by removing the one client that still
needed one. The classic ESP32 firmware resolved `${light1_entity}` and the
service domain while compiling, so a proxy with a stable entity ID was the only
thing it could follow a UI change through — and it reached Home Assistant over
the ESPHome native API, which is the dependency that version exists to remove.
Both went together.

The proxies an installation already had are deleted from the entity registry
the first time each entry loads on the version that removed them: a panel's on
version 6, a source's on version 9. Anything that referenced one has to be
pointed at the real entity.

Capability normalization (decision 7) is unaffected and is what makes that
safe: the client still renders from a plain `controls` list and still never
parses `supported_color_modes`. What changed is which entity ID sits beside
that list, not who works the capabilities out.

Because a panel has no proxies, its domain is no longer fixed either: an
element is deleted and another added, and only the `rid` — never reused —
records that they are different things.

### Decision 4, rewritten: a registry, not N slots

The original decision was a form of exactly N slots and no "add another" loop,
which is what made the six-tile tablet and the four-button ESP32 one mechanism.
It cost the thing users actually asked for: a tablet that draws six tiles and
no more, on a screen with room for far more than six.

A panel now has a list with no fixed length. The form is one page of groups —
Weather, Sensors, Lights, Switches, Climate devices, Covers — each a single selector
holding every entity in it, which both adds and removes. The
only ceiling is the client profile's `entity_limit`: 100 for the tablet, 64
for the paired ESP32, 60 for the same firmware on the 4.3-inch board. They
differ because the tablet's registry is parsed by a
GTK application with a filesystem and never travels into a firmware image,
while the ESP32's is parsed on the device by brace depth with no JSON library,
and is no larger than the number of cells its grid has to put them in.

Every element carries a `rid`: eight hex characters, minted once, never
changed while the element lives and never handed out again after it is
deleted. It exists because the grid a device lets its user arrange has to be
keyed on something, and an entity ID is not that something — Home Assistant
renames entity IDs on request, and a layout keyed on one would scatter the
next time somebody tidied theirs. The integration also records the target's
entity-registry row ID, so the element follows its entity through exactly that
rename.

### Decision 6, rewritten: seven groups with client-specific rendering

The original decision was `light` and `switch` only, with no `climate`, no
`cover` and no `fan`. The registry widens the part of that which was about
*storage* and keeps the part that was about *drawing*.

The form offers seven groups and the payload carries each element's `domain`,
so a thermostat, a cover, a fan, a weather entity or a sensor can be added
now — and a native `fan.*` no longer has to masquerade as a switch to be one.
A media player is not among them: a panel plays from its source, which is a
media player chosen on the same page, and a second one in the registry only
took up a place. An element of that domain stored by an older build is retired
the next time its panel is saved.
Two of the seven have no card, because they need none: they are readings, not
controls. `controls` is the closed list `toggle`, `brightness`, `color_temp`,
`target_temperature`, `percentage`, `position`, `stop`; `light`, `switch`,
`fan`, `climate` and `cover` resolve to something in it and `weather` and
`sensor` are carried with an empty list. A client ignores an element whose
domain it cannot draw — the same rule that already covers an unknown control
name. Both panels now draw all five cards, and each was written one client at
a time: the cover card arrived on the T560 first and on the paired ESP32
afterwards, and the fan card landed on both at once. Through every one of
those gaps both clients spoke the same contract version and neither broke on
the other's payload — `fan` is a new group and `percentage` a new control
name, and both were added without moving the version at all. That is the rule
working, not the rule being bent — see **Registry entries** in
[CONTRACT.md](CONTRACT.md).

### Why proxies existed at all — history

This is why the model above was shaped the way it was, and it is kept because
it is also the answer to "why can a panel have a grid and that firmware could
not". Nothing here describes anything that still runs.

ESPHome binds entity IDs at compile time, in both directions:

```yaml
binary_sensor:
  - platform: homeassistant
    entity_id: ${light1_entity}          # state in
```

```yaml
- homeassistant.service:
    service: light.toggle                # domain baked into the button
    data: {entity_id: ${light1_entity}}  # target out
```

A proxy with a stable entity ID was the only way such a device could follow a
slot change made in the Home Assistant UI, and the cost was decision 1: a slot
could not change domain. Replacing a lamp with a plug meant deleting the slot,
creating a new one, and reflashing.

None of that applies to a panel. Both panels resolve everything at runtime —
the entity ID and the service domain, read off the entity they were handed — so
there is nothing to bind at compile time and nothing a proxy would make follow.
That is the whole difference, and it is why the classic firmware could never
have had a grid.

## Client profiles

A profile says how large a client's registry may be and what it can draw for
one element. There is one ceiling per client rather than one per position,
because every element of one panel is drawn the same way.

```python
@dataclass(frozen=True, slots=True)
class ClientProfile:
    slug: str
    name: str                       # shown in the device-type step
    entity_limit: int = 0           # registry size; 0 means "not a client"
    controls: tuple[str, ...] = CONTROL_ORDER   # the registry's ceiling
    has_theme: bool = False         # draws with the `theme` block
    reports_diagnostics: bool = False
    can_dim: bool = True            # the backlight has levels
    screen_off_while_playing: bool = False  # until somebody chooses
    board: str = ""                 # which board's published firmware it runs
    esphome_package: bool = False   # may have been built with ESPHome


# Not a client device: a source is where a Music Assistant player is bound and
# where the queue and playlist sensors live. It draws nothing.
SOURCE = ClientProfile(slug="source", name="Media player source", controls=())

T560 = ClientProfile(
    slug="t560",
    name="T560 panel",
    entity_limit=100,
    controls=("toggle", "brightness", "color_temp"),
    screen_off_while_playing=True,
)

# The same board the classic firmware ran on. No colour temperature: there is
# a tap and one long-press sweep per card, and the sweep is spent on
# brightness. Only the ESP32 clients have a theme and report diagnostics,
# because both are what contract version 9 moved off the ESPHome native API.
ESP32_S3_PANEL = ClientProfile(
    slug="esp32_s3_panel",
    name="ESP32-S3 panel",
    entity_limit=64,
    controls=("toggle", "brightness"),
    has_theme=True,
    reports_diagnostics=True,
    board="esp32-s3-4848s040",
    esphome_package=True,
)

# The same firmware on the Waveshare ESP32-S3-Touch-LCD-4.3, so the same
# controls. Its backlight only switches, and its grid has 60 cells.
ESP32_S3_PANEL_43 = ClientProfile(
    slug="esp32_s3_panel_43",
    name='ESP32-S3 panel 4.3"',
    entity_limit=60,
    controls=ESP32_S3_PANEL.controls,
    has_theme=True,
    reports_diagnostics=True,
    can_dim=False,
    board="waveshare-s3-touch-lcd-4.3",
)
```

A **profile** says what a client can draw and a **board** says which image it
can boot. They are kept apart because the second is what the release index,
the firmware manifest and the image itself are labelled with; see
[CONTRACT.md](CONTRACT.md#panel-firmware-endpoint).

The controls a client actually draws are `target_capabilities &
profile.controls`. A colour-temperature lamp is toggled and dimmed on the
ESP32 panel and gets its full control set on the T560.

`PANEL_PROFILES` is `(T560, ESP32_S3_PANEL, ESP32_S3_PANEL_43)`, and the first
of them is what `panel_profile` returns for a slug it does not know, so a new
profile is appended. `SOURCE` is in `PROFILES` so a
slug read back from storage resolves, and out of `PANEL_PROFILES` because it is
not a device anybody adds — which is also what keeps `panel_profile("source")`
and the long-gone `panel_profile("esp32_s3")` from resolving to something that
would then be sent a registry.

New profiles live in `custom_components/media_controller/profiles.py`.

## Where room controls live

| Client | What it stores | Where | Reason |
| --- | --- | --- | --- |
| T560, ESP32-S3 panel, and later panels | A registry, under `entities`, with the retired rids beside it under `retired_rids` | One config entry per device | A panel announces itself over mDNS, and a discovery flow creates an entry — `async_step_zeroconf` exists on `ConfigFlow` and has no subentry equivalent |

A source stores no room controls at all. It stored four, under `slots`, until
contract version 9 deleted them along with the classic firmware that read
them; the version 4 entry migration removes the key and the proxy rows it left
behind.

A panel entry written under contract version 5 still carries a `slots` key of
its own. It is **not read and not migrated**: the room controls were chosen
again as registry elements. See [Migration](#migration).

A panel entry stores which controller it reads. It never reaches into that
controller's runtime: the three entity IDs it needs are shared through one
`ControllerEntities` object per controller, seeded from the entity registry so
that a panel can load before, or without, its controller.

In the user interface a controller entry is a **media player source**, and its
device is registered as a service so that Home Assistant lists it apart from
the panels. The code keeps the older name throughout — entry data, the shared
runtime records, and a panel's stored `controller_entry_id` — because renaming
those would be a migration that changes nothing anyone can see.

## Flows

### Source config flow — the player, and only the player

Step `controller` asks one question:

```
Music Assistant player   [entity selector, domain=media_player, integration=music_assistant]
```

It asks for no room controls, because a source has none: they belong to the
panels that play from it, and asking for them here would make a source look
like a device with buttons on it, which is exactly the confusion the entry
kinds are meant to avoid.

Step `user` is a menu only when there is something to choose between. With no
source configured, a panel cannot be attached to anything, so the menu is
skipped and `controller` is shown directly.

### Source options flow

One question, because a source has one thing to change: which Music Assistant
player it is bound to. There is no menu.

There was one until contract version 9. Beside the player it offered *Room
controls (classic-firmware ESP32 only)*, a four-slot form for the only client
that read them, and the label named its audience because the majority of
people who saw it would never need it. That client is gone and so is the
step.

### Panel discovery flow

The manifest declares `"zeroconf": ["_media-controller._tcp.local."]`. A panel
publishes that service with `panel_id`, `profile`, and `name` TXT records. On
the tablet `t560-announce-panel` does it with `avahi-publish-service`, so no
code in the panel process is involved; on a paired ESP32 it is an `mdns:`
service in the firmware, with the MAC address as `panel_id`.

This is why the service type is not T560-specific and never was: a second kind
of panel needed a new `profile` record and nothing else, and so did a third.

1. **`zeroconf`** — the unique ID is `panel_<panel_id>`, so a panel that is
   already configured only has its address updated.
2. **`pair`** — the code the tablet is showing, followed by `pair_wait`, a
   progress step that ends when the panel answers with the same code. This is
   first on purpose: it is the only part of the setup that depends on a device
   that may not be listening, and everything after it is pure form-filling.
3. **`controller_link`** — which source the panel plays from. The description
   names the device, its profile, and its registry limit. With no source
   configured this becomes `new_controller`, which asks for a Music Assistant
   player and builds one, so that pairing the first panel is still one
   sitting.
4. **`entities`** — the registry editor, and one form. Every group is a
   multi-entity selector of its own domain, listed in reading order — Weather,
   Lights, Switches, Climate devices, Covers — and each both adds and removes.
   Submitting creates the entry, which is what releases the token; an empty
   registry is a valid answer and the panel simply draws no room controls
   until entities are added.

There is no menu and no step per group. A registry has no fixed size, but a
selector does not either, so all six fit one page, and the whole registry is
rewritten from one submission: a group the form does not send back was
emptied, which is also how Home Assistant reports a cleared field.

Nothing on the page asks for a label. An element still carries one, and a
stored one is still sent and still preferred over the entity's name, but the
form used to ask for it in a box keyed by `rid` — the only key that survives a
rename — which Home Assistant can only render as `name_<rid>` above a legend
explaining what that meant. A tile named as Home Assistant names its entity is
worth more than a page of hex.

`Add device` offers the same thing manually, for a panel that cannot announce
itself, with the panel ID typed in. Editing a panel later opens one page — step
`panel_init` — carrying the source choice above the same registry form; the
device type is not offered again, because it decides the registry limit and
how a stale build is updated. The step is `panel_init` rather than `init` so
that it can be titled apart from the source options flow, and it is a real
step because Home Assistant re-runs the shown step by name when the dialog is
opened.

## Capability normalization

Resolved by the integration when a registry element is saved, and
again when the target becomes available after being missing. The result is
stored alongside the record, so it renders correctly even while its target is
unavailable.

| Target | `controls` | Extra fields |
| --- | --- | --- |
| `switch.*` | `["toggle"]` | — |
| `light.*`, `supported_color_modes == {onoff}` or unknown | `["toggle"]` | — |
| `light.*` with any other colour mode | `["toggle", "brightness"]` | — |
| `light.*` whose modes include `color_temp` | `["toggle", "brightness", "color_temp"]` | `min_kelvin`, `max_kelvin` from `min_color_temp_kelvin` / `max_color_temp_kelvin` |
| `climate.*` listing `off` in `hvac_modes`, or setting both `TURN_ON` and `TURN_OFF` | `["toggle"]` | — |
| `climate.*` with the `TARGET_TEMPERATURE` feature | `["target_temperature"]` | `min_temp`, `max_temp`, `target_temp_step` from the entity's own |
| `fan.*` — always | `["toggle"]` | — |
| `fan.*` with the `SET_SPEED` feature | `["percentage"]` | `percentage_step` from the entity's own, when it reports a useful whole percent |
| every other domain in the registry | `[]` | — |

The two climate rows combine, and so do the two fan rows: a fan carries
`toggle` unconditionally — every `fan` entity implements turn-on and
turn-off, there is nothing to gate it on — and adds `percentage` when it can
be driven to a speed. Preset modes, oscillation and direction set no
`controls`: neither panel has a gesture for them, an entity that supports only
them is a plain `toggle`, and an unknown future fan feature is ignored the
same way an unknown control name is.

`TARGET_TEMPERATURE_RANGE` without `TARGET_TEMPERATURE` gets **no** setpoint
control: that entity has a high and a low and no single number a card could
move, and writing the wrong field would be worse than drawing nothing.

The three temperature bounds carry **no unit**. They are whatever the entity
reports — which is the unit Home Assistant is configured in — and the
integration converts nothing; a card draws a bare degree sign. The fallbacks
where an entity reports none are Home Assistant's own Celsius defaults, 7 to
35 by 0.5.

An element of the last row is still sent, with an empty list. A client that
has a card for its domain draws a reading, as both panels do for `weather` and
`sensor`, and a client that has none ignores the element.

Every mode except `onoff` and `unknown` implies brightness in Home Assistant,
so brightness is derived from the set difference, not from an allow-list.

Some Home Assistant light groups expose their effective `brightness` or
`color_temp_kelvin` state attributes without a complete
`supported_color_modes` value. The integration uses those attributes as a
fallback. Only whether they are there counts and not what they say, so dimming
a lamp changes none of its controls.

## Entities

### Slot proxies — removed

There are none. They were one `light` or `switch` entity per configured slot,
registered as `f"{owner_id}_slot_{n}"`, and every one of them is deleted from
the entity registry the first time its entry loads on the version that removed
it — a panel's on contract version 6, a source's on version 9.

Both spellings are looked for when they are deleted. Integration `0.8.2`
registered `<entry>_light_1_entity` and the three beside it; the version after
it renamed the same rows to `<entry>_slot_1`, and an installation that skipped
straight past has only the first shape.

### Registry elements

No entity of any kind. An element is a stored record and a line in the config
sensor payload, and the client calls the real entity's own services. That is
what makes the registry affordable: 100 tablet elements would otherwise be 100
extra Home Assistant entities that nothing but the tablet would ever look at.

The display name a client draws is the element's `name`, which lives only in
the config payload. Nothing in Home Assistant carries it, because nothing in
Home Assistant represents an element.

Colour temperature is the one capability worth naming here, because it is why
the proxies existed in their final form: a proxy light built its
`supported_color_modes` from a stored snapshot so that a client could reach a
lamp's colour temperature through it. A client now reads `controls`,
`min_kelvin` and `max_kelvin` off the element and calls
`light.turn_on` on the real entity, which needs no entity in between.

### Config sensor

One per config entry: `sensor.<panel>_config` for each panel and
`sensor.<source>_config` for each media player source. State is the constant
`ok`; everything is in attributes, like the existing queue and playlist
sensors.

Both name the three entities a client reads. Only a panel's carries room
controls, in `entities`, and this is what a tablet gets:

```json
{
  "profile": "t560",
  "player": "media_player.kitchen",
  "queue": "sensor.controller_queue",
  "playlists": "sensor.controller_playlists",
  "entity_limit": 100,
  "entities": [
    {
      "rid": "a3f1c92d",
      "entity": "light.desk_lamp",
      "name": "Desk lamp",
      "domain": "light",
      "controls": ["toggle", "brightness", "color_temp"],
      "min_kelvin": 2200,
      "max_kelvin": 6500
    },
    {
      "rid": "7c04b1e9",
      "entity": "switch.coffee_machine",
      "name": "Coffee machine",
      "domain": "switch",
      "controls": ["toggle"]
    }
  ],
  "revision": 2988017141,
  "contract_version": 9,
  "skin_select": "select.kitchen_tablet_player_skin",
  "player_playing": false,
  "settings": {
    "poll_interval_ms": 1000,
    "playlist_poll_interval_ms": 60000,
    "screen_off_seconds": 30,
    "screen_off_while_playing": true,
    "player_skin": "cassette"
  },
  "commands": {
    "display": {"state": "off", "at": 1756800000000},
    "restart": {"at": 1756800000200},
    "page": {"value": "room", "at": 1756800000300}
  },
  "room_states": {
    "a3f1c92d": ["on"],
    "7c04b1e9": ["off"]
  }
}
```

An ESP32 panel gets the same with its own `profile` and `entity_limit`, and
with a `theme` block besides. A source gets no more than this:

```json
{
  "profile": "source",
  "player": "media_player.kitchen",
  "queue": "sensor.controller_queue",
  "playlists": "sensor.controller_playlists",
  "revision": 2098342174,
  "contract_version": 9
}
```

- `entities` is a list and is rendered in the order it arrives. A panel with
  no room controls is sent an empty one, which is not the same as a source,
  which is sent none.
- `revision` is a checksum of the **layout** — everything above it, `entities`
  included — and not a counter: it changes whenever the layout changes and is
  stable across restarts without extra stored state. A client that sees an
  unchanged revision skips re-layout. Everything below it is deliberately
  outside it, because it is applied without rebuilding anything.
- `skin_select`, `player_playing`, `settings`, `theme`, `commands` and
  `room_states` appear only on `panel` config sensors; a source is sent none
  of them. The camera block stays on the tablet: it is read by a daemon that
  never talks to Home Assistant. See
  [CONTRACT.md](CONTRACT.md#config-sensor-attributes) for every key and for
  the endpoint a panel reports its battery and display state to.

Real attributes, not an encoded JSON string. The queue sensor's string form is
kept for the queue only; see [CONTRACT.md](CONTRACT.md).

### Recorder

Add `custom_components/media_controller/recorder.py` with
`async_exclude_attributes` covering the config sensor payload, and the existing
`queue` and `playlists` attributes while we are there. They currently write a
large JSON blob to the database on every queue change.

## Panel identity

A panel is identified by a **per-device ID**, not by its hostname. Two tablets
flashed from the same image share a hostname, and would then claim the same
Home Assistant device and overwrite each other's configuration.

The ID is `t560_<first 8 hex of sha256(hardware address)>`, written once to
`~/.config/t560-music-panel/panel-id`. An underscore, not a dash: the ID ends
up inside an entity ID.

| Event | Identity | What the user does |
| --- | --- | --- |
| Application update or reinstall | unchanged — the file is in the preserved config directory | nothing |
| Tablet wiped | unchanged — derived from the same hardware address again | approve one re-pairing |
| A second tablet | different — a different hardware address | add it as its own device |

`t560-announce-panel` publishes that same file's value and never derives one
of its own, so the announcement and the application can never disagree.

The panel does not guess its config sensor either. Home Assistant derives that
entity ID from the device name, so two panels named alike get `_config` and
`_config_2`; the entity ID is therefore handed to the panel during pairing and
cached. Guessing it was the second way two tablets could have read each
other's layout.

## Pairing

A panel has no keyboard, so its token cannot be typed on it, and Home
Assistant cannot push anything to a tablet that serves nothing. The panel asks
instead.

1. A panel with no token shows a six-digit code, generated once and cached so
   that a watchdog restart does not change the number being read out.
2. It polls `POST /api/media_controller/provision` every three seconds with
   its panel ID and that code.
3. Home Assistant answers only for an **approved** pairing. Approval happens
   in the flow that adds the panel — as its **first** step, before the
   source and the room entities — or, for a panel that already exists, through
   the standard reauthentication prompt, which the endpoint raises the first
   time an unapproved panel asks.
4. The first poll carrying the right code **confirms** the pairing. That is
   what the setup form waits for: it asks nothing else until the right device
   has answered, so nobody chooses room entities for a tablet that turns out
   to be off. Five wrong codes cancel the approval and the form says so.
5. A confirmed pairing does not yet hand anything over. The token is minted
   when the form is finished, and travels on the first poll after the panel's
   config entry and its config sensor exist. Until then the answer is
   `202 pairing_pending` and the panel keeps asking; each correct poll extends
   the window, so a slow setup cannot expire underneath it.
6. On success the panel receives the token and its config sensor's entity ID,
   stores the token with mode `0600`, and restarts into normal operation.

Holding the token back until the entry exists is also what makes the config
sensor's entity ID always correct: it is read from the entity registry at the
moment it is handed over, never guessed. And the token is not merely withheld
until then, it is not minted until then: a setup closed halfway through leaves
an approval that expires and nothing else.

The token belongs to a dedicated non-administrator user, `Media Controller
<name>`, so it can be revoked on its own. Re-pairing mints a new token and
revokes the old one, but only after the new one exists, so a failure cannot
leave a panel with neither. Removing the panel revokes the token and deletes
the user once it owns nothing else.

### Why an unauthenticated endpoint is acceptable

It has to be: a panel asking for its first token has no credentials to
present. What guards it, in `pairing.py` and covered by `tests/test_pairing.py`:

- it answers only while an approval is open for **that** panel ID;
- only for a code shown on the device's own screen;
- for at most five minutes after the last correct poll;
- exactly once — a replay gets nothing;
- and five wrong codes cancel the approval.

An approval is per panel ID, so one tablet's approval can never hand a token
to another.

### What this does not protect against

A device on the same network that can both see the panel's screen and reach
Home Assistant could claim the token while that window is open. That is the
same trust boundary as reading the code aloud in the room, and it is the
reason the window is short and single-use rather than open.

## Client changes

Both kinds of panel read `entities` from their config sensor, can draw a card
for any element whose domain they know, and call the real entity. Neither has a
number of room controls built into it, and neither reads a slot.

### T560

- `app_config.h` — a `PanelLayout` holds the three controller entities and the
  room controls in an array with no fixed length. `PANEL_ENTITY_LIMIT` is what
  a payload is trusted up to and not a number of tiles.
- `app_config.c` — `config.ini` keeps the Home Assistant address, the panel ID,
  the config sensor's entity ID and the tablet-local settings. It names no room
  entity and no label.
- `panel_config.c` — parses the config sensor and caches the accepted payload
  in `~/.cache/t560-music-panel/layout.json`. Only a payload the panel accepted
  is cached, so an unusable one never becomes the layout of the next boot.
- `application.c` — the config sensor is asked for first in every poll cycle,
  and nothing else is requested until the first layout has arrived. When
  `revision` changes and only names and icons moved, the page is repainted in
  place. Anything else quits the process, exactly as a `config.ini` change
  does, and the watchdog restarts it against the fresh cache within about two
  seconds.
- `panel_ui.c` — draws the cards where `panel_grid.c` says they were arranged,
  one element each. A card offers the ADJUST sheet only when its element has something
  to adjust, and the sheet shows only those controls. A card with no icon of
  its own draws the one of its domain.

Start-up has two paths. With a cached layout the window is built immediately,
which is also what makes the panel usable while Home Assistant is down. Without
one — a tablet that has never reached Home Assistant — a placeholder is shown
until the first successful read.

### Still on the tablet

`[panel]` and `[camera]` stay in `config.ini`. `t560-power-button.py` and
`t560-motion-detector.py` read them directly, and giving each daemon its own
Home Assistant client and token would be worse than leaving three timing
values local. Moving them means adding per-panel settings entities to the
integration and having the panel materialize a derived ini for the daemons to
read on `SIGHUP`; the panel would stay the only HTTP client on the tablet.
That work is not done.

### ESP32

- `firmware/media-controller-paired.yaml` — polls the config sensor whose
  entity ID it was given at pairing. When `revision` changes, the payload's
  registry goes to the grid component; `room_states` goes to it from every
  payload that differs from the last one.
- `components/media_controller_grid/` — reads `entities` with the `json`
  component and draws the cards on the grid the user arranged, one element
  each. It also serves the layout editor.

No entity ID, service domain or number of cards is compiled into the image, and
a picture chosen for a card is downloaded, so changing what is on the room page
never needs a reflash. Only a new kind of card does. See
[ESP32_PAIRED_CONTROLLER.md](ESP32_PAIRED_CONTROLLER.md#room-controls).

## Migration

Config entries are at version **4**, `ENTRY_VERSION` in `const.py`. Version 3
dropped the "Media Controller – " prefix from a source's title. Version 4
removes a source's slots: the stored block, the four version 1 keys that came
before it, and the proxies of both. A panel entry only gets the new number.

A panel created while panels were still config subentries has to be removed
and added again: an entry and a subentry are different records. Its entities
are cleaned up on the first load, and nothing else in Home Assistant is
affected.

### Version 1 to version 2 — history

This is how four named entities became four slots. None of it runs any more:
an entry still at version 1 goes straight to version 4, which removes what it
finds of either.

`async_migrate_entry` rewrote `data` and `options` into the slot list, and
renumbered the four proxies in the entity registry:

| Old key | New slot | `unique_id` before | `unique_id` after | Entity ID |
| --- | --- | --- | --- | --- |
| `light_1_entity` | 1 | `{entry_id}_light_1_entity` | `{entry_id}_slot_1` | unchanged |
| `light_2_entity` | 2 | `{entry_id}_light_2_entity` | `{entry_id}_slot_2` | unchanged |
| `fan_entity` | 3 | `{entry_id}_fan_entity` | `{entry_id}_slot_3` | unchanged |
| `ac_entity` | 4 | `{entry_id}_ac_entity` | `{entry_id}_slot_4` | unchanged |

The `unique_id` was rewritten rather than kept, so that one scheme covered
every slot and no entity code carried a legacy branch. What the classic ESP32
read was the **entity ID**, and changing a `unique_id` does not change that:
the registry kept the same row, so `light.<controller>_light_1` and the rest
survived and no device needed a reflash. Only the display names became
`Slot N`.

New installations got `light.<controller>_slot_1`, and the two spellings lived
side by side until contract version 9 deleted both.

A slot number never shifted. A version 1 entry that configured only
`ac_entity` became slot 4, not slot 1, because the ESP32 button that read that
proxy had to keep reading it.

Labels were empty after the migration, so tiles fell back to `friendly_name`
until the user set them.

### Slots to registry: deliberately not migrated

Contract version 6 raises no config entry version and writes no migration for
a panel's slots, and that is a decision rather than an omission.

A slot could be turned into a registry element mechanically — the target, the
label and the resolved controls are all there. What cannot be carried across
is the thing the slot was: a *numbered position* that a proxy entity stood in
and that other things in Home Assistant may reference. A migration would
produce elements pointing at the real entities while deleting the proxies
underneath any automation, script or dashboard card that named one, and it
would do so silently. Asking for the room controls to be chosen again is one
short form and leaves the user looking at exactly what they now have.

So on the first load under version 6 a panel entry:

- keeps its identity, its token, its pairing, its settings and every entity it
  owns except the proxies;
- has `light.<panel>_slot_<n>` and `switch.<panel>_slot_<n>` removed from the
  entity registry by the orphan sweep that already runs at setup;
- keeps its stored `slots` key, unread. Nothing writes it again, and the first
  save from the options flow replaces the options mapping with `entities` and
  `retired_rids`;
- publishes a payload with an empty `entities` list until room entities are
  chosen.

Nothing about a controller entry changed then, and no controller migration was
involved: `ENTRY_VERSION` stayed 3 until contract version 9.

## Contract version 2

Changes to record in [CONTRACT.md](CONTRACT.md) before any code lands:

1. Proxy lights forward colour temperature and mirror the target's colour
   modes. The note telling clients to bypass the proxy for colour temperature
   is removed.
2. New `sensor.<client>_config` entity and its payload shape.
3. Slot proxies replace the four named proxies; both entity ID spellings are
   valid.
4. Clients must cache the last known configuration and start from the cache.
5. Clients still request single entities. `/api/states` in full stays
   forbidden.

## Tests

- `tests/test_transformations.py` — config payload construction, the revision
  changing with the configuration, and that a panel is sent `entities`, a
  source no room controls, and neither of them `slots`.
- `tests/test_registry.py` — `rid` generation, stability across an entity
  rename and non-reuse after a deletion; the 100, 64 and 60 limits, an empty
  registry, and a registry exactly at its limit; Cyrillic labels.
- `tests/test_profiles.py` — the capability normalization table above,
  including `onoff`-only lights, missing targets, and a domain with no card;
  and what each profile says about its hardware.
- `tests/test_migration.py` — a source loses its slots block and the four
  version 1 keys and keeps everything else, and a panel's slots are not
  migrated into the registry.
- `tests/test_pairing.py` — what guards the unauthenticated endpoint: single
  use, expiry, attempt limit, and that one panel's approval never serves
  another.
- `clients/t560/tests/test_panel_config.c` — parsing the config payload,
  including an unknown control name, which must be ignored rather than fatal.

None of these need a Home Assistant runtime: every rule they cover lives in a
module with no Home Assistant imports, which is why `transformations.py`,
`profiles.py`, `registry.py`, and `pairing.py` are separate from the entities
and the view that use them.

## Order of work

These three steps are history: they built the slots, and contract version 9
removed them.

1. **Integration.** Done in `0.8.2`: profiles, migration, slot proxies with
   capability forwarding, config sensor, recorder exclusion, `strings.json`.
   The ESP32 kept working unchanged, because its entity IDs were preserved.
2. **T560.** Done: config sensor, dynamic tiles, offline cache, mDNS
   announcement, per-device identity, and pairing. `config.ini` became
   optional; only the token file remains, and the panel writes that itself.
3. **ESP32 firmware.** Done: labels and tile visibility from the config
   sensor, and the `config_entity` substitution that named it. Contract
   version 2 was recorded, with every consumer updated.

The ESP32 was not part of the pairing work: the classic firmware took its token
from `secrets.yaml`, which was edited where the device YAML was edited, not on
the device. The paired firmware that replaced it pairs as the tablet does.

### The registry, contract version 6

1. **Integration.** Done: the `entities` block, `registry.py`, the per-profile
   limits, the grouped flow, the removal of panel slots and their proxies, and
   this document and [CONTRACT.md](CONTRACT.md). Nothing about the classic
   ESP32 changed.
2. **T560.** Done: the registry keyed by `rid`, the grid the user arranges,
   the editor the panel serves, and the durable copy of the layout the backup
   endpoint holds.
3. **Paired ESP32 firmware.** Done: it reads `entities` with the `json`
   component rather than by brace depth, its config-sensor response buffer is
   32 kB so that sixty-four Cyrillic names are not cut off in flight, and its
   room page is the grid below rather than four fixed buttons.
4. **The grid the user arranges on the device.** The reason `rid` exists. Done
   on both panels. The classic firmware never had one and could not have: it
   resolved entity IDs and service domains while compiling. See
   [ROADMAP.md](ROADMAP.md) §4 and
   [ESP32_PAIRED_CONTROLLER.md](ESP32_PAIRED_CONTROLLER.md#why-a-grid-is-possible-at-all).

   The two grids share a document format and nothing else. It is version 1,
   `{"v":1,"cols":..,"rows":..,"cards":[{"x","y","w","h","rid","icon"}]}`,
   with geometry in **cells** and identity in `rid`; each client refuses a
   version it does not know, and the ESP32 also a grid that is not its own. The
   T560 draws 10 x 14 cells and the ESP32 8 x 8 of 60 px — or, on the
   4.3-inch board, 10 x 6 and 6 x 10 of 80 px — and each stores it the way its
   hardware allows — a file next to `config.ini` on the tablet, an NVS blob of
   about 500 bytes on the ESP32, one for each arrangement.
5. **Two arrangements on the 4.3-inch board.** Done. The display is not
   square, so the panel is arranged once for landscape and once for portrait,
   and turning it switches between them. The line between the two follows the
   registry:

   - **per place**, and therefore separate: the cell and the span;
   - **per card**, and therefore the same in both: the name and the icon,
     which live in the registry under the `rid`, and everything the entity
     decides, such as its controls.

   An element added in Home Assistant gets the first free place in both
   arrangements, two cells square or one where two do not fit, and one that is
   removed leaves both. Where a grid is full, the new element waits in the
   editor's list. The editor on the device edits the arrangement on screen, so
   taking a card off the page there takes it off that one only, and it is not
   put back. None of this automatic placing is copied to Home Assistant: a
   panel that has just been wiped fills itself with default cards, and the
   copy to restore has to survive that.

   The 480 x 480 panel keeps its own older rule: an element added later waits
   in the editor's list, and the card of a removed one stays until somebody
   removes it.
