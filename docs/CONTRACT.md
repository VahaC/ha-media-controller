# Client contract

Everything a client needs from Home Assistant is listed here. The
`media_controller` integration is the only producer; the ESP32-S3 firmware and
the T560 panel are consumers. Nothing else may be assumed.

Treat this file as the change-control surface: a change to anything below
affects released devices in the field. A change to code that is not described
here affects one component only.

Contract version: **9** (matches integration `1.9.x`).

Every version so far has been purely additive. Version 2 added the config
sensor and let proxy lights forward colour temperature. Version 3 added two
optional blocks to the config sensor — `settings` and `commands` — the entities
a panel device owns itself, and one endpoint a panel reports its own hardware
state to.

Version 4 adds a second ESP32 firmware that pairs like the tablet and reads
everything below at runtime. It changes no payload and no entity: what it
changes is who the sentences are about. Statements that named "the ESP32" as
the client that cannot cache, cannot be a panel, or reads its entity IDs from
substitutions now say "the classic ESP32 firmware", because the paired one does
all three the way the tablet does. A client may also apply only part of
`settings` and ignore the rest, which is new only as a written rule.

Version 5 makes the number at the top of this file something code compares
rather than prose nobody reads. Both halves now carry it: the integration
publishes `contract_version` in the config sensor, and a panel reports its own
in its status report. A panel and an integration that no longer speak the same
protocol therefore say so — Home Assistant raises a repair issue naming a
panel that is behind, and a panel that finds Home Assistant behind reports it
where its own user looks — instead of silently dropping half of what the other
sends. See **Version compatibility** below. The classic ESP32 firmware neither
sends nor reads the field and is untouched by it.

Up to and including version 5 nothing was removed and no entity any earlier
client read was renamed, so an older client kept working: it simply ignored
what it did not understand. The two fields version 5 added are optional in
exactly that sense — every build from before it omits them, and an absent
value means "older" rather than an error.

Version 6 is the first version that **takes something away**, and only from
panels. A panel's four-to-six fixed room slots are replaced by an unbounded
registry of entities, carried in a new optional `entities` block. With the
slots go the proxy entities a panel owned — `light.<panel>_slot_<n>` and
`switch.<panel>_slot_<n>` are deleted from Home Assistant, because a registry
with no upper bound would otherwise create an unbounded number of them and
neither panel needs one: both learn entity IDs at runtime. A panel is
therefore no longer sent `slots` at all, and its room controls have to be
chosen again. See **Registry entries** and **What version 6 breaks** below.

Version 6 also gives a panel two things the registry needs to be usable on the
device: `skin_select`, the entity a panel writes when a person picks a skin on
the tablet rather than in Home Assistant, and an endpoint where a panel keeps
a durable copy of the grid it arranges its registry into. Both are additive
and optional, and the classic ESP32 controller is sent neither. See **Panel
layout endpoint** below.

The classic ESP32 controller is untouched by all of it. It still receives
`slots`, still addresses proxies, and still behaves exactly as it did under
version 5: it resolves both entity IDs and service domains while compiling, so
proxies are the only way it can follow a change made in the Home Assistant UI,
and a registry it cannot read would be of no use to it. It is sent no
`entities` block, exactly as it is sent no `settings` and no `commands`.

Version 7 is additive again. It defines the current registry card vocabulary:
`climate` and `cover` controls, and read-only `weather` and `sensor` blocks,
alongside the existing `light` and `switch` cards. A client may implement only
the domains and controls its hardware and interface can draw; it ignores the
rest without rejecting the payload.

The sixth group, `media_player`, is no longer offered: a panel already plays
from a media player of its own, chosen on the same page and drawn by the
player card, so a second one in the registry only took up a place. The payload
is unchanged by that — an element of any domain still travels, and a client
still ignores one it cannot draw — so nothing about this version moves. A
`media_player` element stored by an older build is retired the next time its
panel is saved.

The **cover card** is part of version 7. A `cover` element resolves to as many
as three controls — `toggle`, `position` and `stop` — and a blind, a shutter
or an awning becomes something a client can act on rather than a tile that
answers nothing. How far open a cover is adds no field to the payload: it
arrives as an ordinary attribute of the entity a client already polls. The
T560 panel draws the full cover card; the paired ESP32 draws the toggle half
of it — OPEN/CLOSED with a tap — because its panel profile strips `position`
and `stop` before they reach the device, and it has no slider gesture left
to spend on them.

The **weather block** is also part of version 7. A `weather` element
still carries an empty `controls` list, because there is nothing to act on:
no new control name is introduced and no field is added to the payload,
because the condition is the entity state itself and the temperature and
humidity arrive as ordinary attributes of the entity a client already polls.
What changes is only what a client draws: a block with the forecast — the
condition and the temperature, with the humidity where it is reported —
instead of a button that answers nothing. A tap on it acts on nothing, it
never shows a pressed state, and it never opens the adjustment sheet.

Both panels draw the block: the T560 panel and the paired ESP32 firmware
alike. A client that cannot draw a domain still ignores that element, as the
rule below allows — it is just that no maintained client is such a client
for weather any more.

That is deliberate, and the rule that makes it possible is already written
below: **a client that does not know a value in `controls` ignores it, and a
client that cannot draw a domain ignores that element.** A panel running
version 6 that is handed a version 7 payload ignores the names and domains it
does not know and otherwise keeps working. Clients that both report contract
version 7 may still draw different subsets of the registry.

What version 7 adds, precisely:

- one value in `controls`: `target_temperature`, a single setpoint a card can
  move;
- three keys beside it — `min_temp`, `max_temp` and `target_temp_step` —
  present only when `controls` contains `target_temperature`, exactly as
  `min_kelvin` and `max_kelvin` are present only with `color_temp`;
- two cover controls, `position` and `stop`; the current position remains an
  ordinary state attribute rather than part of the config payload;
- `climate` and `cover` gain actionable card definitions, while `weather` and
  `sensor` are defined as read-only blocks.

`toggle` is **not** new and means on a thermostat what it has always meant:
the element can be turned off and on again. See **Climate cards** below.

**Discovery and pairing** was written down after version 7 and moves no
version number either. Not one payload, entity or endpoint below it changed:
what it does is record a rule that was already true — the port in a client's
discovery record decides which way round pairing runs — and specify the three
routes a client that advertises a port has to serve. The T560 panel advertises
port 0, serves none of them, and is unaffected. See **Discovery and pairing**
below.

**Card appearance** was added after version 7 and moves no version number,
for the same reason **Room states** below does not: nothing already in the
payload changes shape, and a client that knows none of it behaves exactly as
it did before any of it existed. It is three things:

- one optional key on a registry element, `icon`, naming a picture from a
  catalog the integration publishes. An older client ignores it and draws
  whatever it drew before;
- two read-only endpoints, **Card artwork** below, that publish the catalog
  and serve one picture at a time. A client that does not ask never learns
  they exist;
- one write endpoint, **Card appearance endpoint** below, through which a
  panel that hosts its own layout editor asks Home Assistant to store the
  display name and the icon of an element it already draws.

`name` is not new either, and neither is where it comes from. What is new is
that something can now set it: the field has been in the registry since
version 6 and no flow wrote it, so every tile has been named after its Home
Assistant entity. See **Display names** below.

Version 8 is additive and is about one thing: a panel on a wall can be moved
to a newer firmware without being taken off the wall. Until now it could not
be, and the consequence was not that panels were updated late — it was that
they were never updated at all, so no firmware fix, including a security one,
could reach an installed device.

It adds one command and one endpoint:

- **`update`** in `commands`, naming a firmware version and nothing else. See
  **Panel commands**;
- **the firmware endpoint**, where a client that has been sent that command
  asks for the rest and then fetches the image. See **Panel firmware
  endpoint**, which also says what a client has to do to be updatable at all.

Both are optional in the sense every earlier addition was: a client that
cannot install a firmware ignores the command, exactly as the rules for
commands already require, and never calls the endpoint. That is what the T560
panel does — it is deployed over SSH and is unchanged by this version in
every respect except the number it reports. The classic ESP32 controller
reads neither `commands` nor `contract_version` and is untouched.

The one thing version 8 cannot be additive about is the past. A client built
before it has no update client in it at all, so there is nothing to send the
command to, and Home Assistant does not send one: it offers an update only to
a client reporting contract 8 or later. Such a panel is moved forward once
over USB, and then never again.

Version 9 removes the ESPHome integration from the picture entirely. Up to
version 8 a paired panel still spoke the ESPHome native API alongside
everything in this document, and a dozen of the entities a user saw in Home
Assistant came from the **ESPHome integration** rather than from
`media_controller`: the backlight, the screen style, the screen timeout, the
theme colours and opacities, and the heap and reset diagnostics. A new panel
appeared in ESPHome as a discovered device and asked to be adopted.

It no longer does. `api:` is gone from the shipped firmware, and with it the
`_esphomelib._tcp` mDNS record that ESPHome's zeroconf discovery looks for:
there is nothing left for that integration to find. A panel is discovered on
`_media-controller._tcp` and paired with a six-digit code, and every entity a
user sees comes from `media_controller` over this contract. ESPHome remains
the compiler that builds the firmware and nothing else.

Two things move into this contract to make that possible, and both are
additive:

- **`theme`**, a new optional block in the config sensor carrying eight
  colours and four opacities. It replaces the twelve ESPHome entities that
  were the only way to restyle the player, and it is what makes them
  replaceable at all;
- **a `diagnostics` block** in the status report, carrying six memory and
  loop-time readings and the reason for the last reset. It replaces the seven
  ESPHome diagnostic entities.

One thing is **removed**, and it is the first removal since version 6:

- **`slots` and `slot_count` are gone**, along with the classic firmware that
  was the only client that ever read them and the proxy entities it addressed.
  That firmware was built on `platform: homeassistant` sensors and
  `homeassistant.service` calls — it required the ESPHome integration by
  construction — so it could not survive this version in any form. See **What
  version 9 breaks** below.

One thing that was written down as not working now works: a paired ESP32
applies `settings.screen_off_seconds`. Version 8 said it did not, because its
own ESPHome *Screen Timeout* number owned the value and two owners for one
setting is a bug waiting to happen. That number is gone with the rest of them,
so there is one owner again.

Both additions are optional in the sense every earlier one was. A panel on
version 8 reads a payload with a `theme` block it does not know and ignores
it; a panel on version 9 works against an integration still on version 8,
which simply sends no `theme` and receives no `diagnostics`. The removal is
not additive, and is admissible only because the single client that read
`slots` is deleted in the same change. See **Version compatibility**.

**A second ESP32 board** was added after version 9 and moves no version
number, for the same reason **Card appearance** did not. The paired firmware
now runs on two boards, and each is a client of its own with a profile of its
own:

| Client | `profile` | `board` | Display |
| --- | --- | --- | --- |
| ESP32-S3 panel | `esp32_s3_panel` | `esp32-s3-4848s040` | 480 x 480 |
| ESP32-S3 panel 4.3" | `esp32_s3_panel_43` | `waveshare-s3-touch-lcd-4.3` | 800 x 480, or 480 x 800 turned |

They run the same firmware, so whatever this document says of the paired
ESP32, or of the ESP32-S3 panel in a table that has one row for it, is true of
both unless the 4.3-inch board is named separately. Five things are new, and
none of them reaches a client or an integration already in the field in a form
it has to understand:

- one value of `profile`, which only the new board announces. An integration
  that does not know it has to be upgraded before that board is added, and
  nothing else in the house is affected. See **The discovery record**;
- a client may have a backlight that only switches. It reports
  `brightness: -1`, which this document already defined, and Home Assistant
  creates no brightness number for it. See **Entities**;
- one key in the firmware manifest, `board`, and one rule for the client that
  reads it. See **Panel firmware endpoint**;
- one key in the status report, `board`, by which Home Assistant notices a
  panel that was added as the wrong one of the two. See **The board a panel
  reports**;
- one key in the release index, `boards`. See **The release index**.

**Screen off while playing** was added after version 9 and moves no version
number either. It is one key in `settings`, `screen_off_while_playing`, and one
top-level attribute of a panel's config sensor, `player_playing`. Nothing
already in the payload changes shape, and neither half has to be upgraded for
the other: a client that knows neither key goes on doing what it did, and a
client that finds them absent does the same. The setting is absent until
somebody chooses, so an upgrade on its own changes no panel's behaviour. See
**Screen off while playing** under **Panel settings**.

**Following a renamed config sensor** was added after version 9 and moves no
version number either. It is one optional key, `config_entity`, in the `200`
answer to a status report. An older client ignores it and an older integration
does not send it, so neither half has to be upgraded for the other. See **The
answer to a report** under **Panel status endpoint**.

## Producer

`custom_components/media_controller` creates one device per configured Music
Assistant player. Entity IDs come from the Home Assistant entity registry, so
they are per-installation and must be configurable in every client. Never
hardcode them.

## Entities

| Entity | Platform | Purpose |
| --- | --- | --- |
| `sensor.<controller>_queue` | sensor | Bounded queue window |
| `sensor.<controller>_playlists` | sensor | Library playlists |
| `sensor.<client>_config` | sensor | What one client reads its configuration from |

There are no proxy entities. Version 6 removed a panel's and version 9 removed
the last of them with the classic firmware, so every client is handed real
entity IDs in the `entities` block and addresses them directly.

A **panel** device carries these as well. A source has none of them, because
it is not a client; the paired ESP32 firmware and the tablet both have all of
them, except where a client says otherwise below:

| Entity | Platform | Purpose |
| --- | --- | --- |
| `sensor.<panel>_battery` | sensor | Reported charge, percent |
| `sensor.<panel>_uptime` | sensor | When the application last started |
| `sensor.<panel>_last_report` | sensor | When the tablet was last heard from |
| `sensor.<panel>_wifi_signal` | sensor | Reported signal strength, dBm |
| `sensor.<panel>_temperature` | sensor | Reported tablet temperature, °C |
| `binary_sensor.<panel>_charging` | binary_sensor | Reported charger state |
| `binary_sensor.<panel>_connected` | binary_sensor | Whether reports arrive |
| `select.<panel>_page` | select | The page the panel is showing |
| `select.<panel>_player_skin` | select | `player_skin`; options are the client's own |
| `switch.<panel>_screen` | switch | Backlight on or off |
| `number.<panel>_screen_brightness` | number | Backlight level, percent, where the client can dim it |
| `number.<panel>_poll_interval` | number | `poll_interval_ms`, in seconds |
| `number.<panel>_playlist_poll_interval` | number | `playlist_poll_interval_ms`, in seconds |
| `number.<panel>_screen_off` | number | `screen_off_seconds` |
| `switch.<panel>_screen_off_while_playing` | switch | `screen_off_while_playing` |
| `select.<panel>_screen_rotation` | select | `screen_rotation`, in clockwise degrees |
| `button.<panel>_restart` | button | Restart the panel application |
| `update.<panel>_firmware` | update | A newer firmware, where the client can install one |

The three interval numbers are shown in seconds and stored on the config entry
in the units the payload uses. `screen_off` accepts 0, meaning never.

`player_skin` exists for every client that draws more than one layout, and its
options are that client's own names — see **Panel settings** below. A client
that draws one interface gets no such entity. `screen_rotation` works the same
way: its options are the angles the client's profile says it can apply.

`switch.<panel>_screen_off_while_playing` is a setting and
`switch.<panel>_screen` is not, although both are switches. The first is what
Home Assistant wants, so it is available whether or not the panel is reporting,
and until somebody uses it, it shows what the client's profile says that client
does on its own: off for both ESP32 boards, on for the T560. The second is what
the backlight is doing now.

`screen_brightness` exists only for a client whose profile says its backlight
can be dimmed. The ESP32-S3 panel 4.3" switches its backlight through an I/O
expander and has no level to set, so it has no such entity: `switch.<panel>_screen`
is the whole of what its backlight does. That is a different case from a client
that has a level and cannot write it, which keeps the entity and leaves it
unavailable; see `brightness` under **Panel status endpoint**.

A panel whose profile carries a **theme** — the paired ESP32 firmware — has
twelve more, all of them configuration entities, and they are the twelve keys
of the `theme` block above:

| Entity | Platform | Purpose |
| --- | --- | --- |
| `text.<panel>_color_<name>` | text | One of the eight colours, as `#RRGGBB` |
| `number.<panel>_opacity_<name>` | number | One of the four opacities, 0 – 255 |

A panel whose profile says it **reports diagnostics** and **accepts a push** —
again the paired ESP32 firmware — has fourteen more, all of them diagnostic
entities. `sensor.<panel>_reset_reason` and `sensor.<panel>_push_state` are
enabled by default. The other twelve are **disabled by default**: enable one
from the entity's settings when a panel needs debugging. Every one that reads a
key of `diagnostics` is unavailable until that key arrives in a status report:

| Entity | Platform | Purpose |
| --- | --- | --- |
| `sensor.<panel>_heap_free` | sensor | `diagnostics.heap_free`, bytes |
| `sensor.<panel>_heap_max_block` | sensor | `diagnostics.heap_max_block`, bytes |
| `sensor.<panel>_heap_min_free` | sensor | `diagnostics.heap_min_free`, bytes |
| `sensor.<panel>_heap_fragmentation` | sensor | `diagnostics.heap_fragmentation`, percent |
| `sensor.<panel>_psram_free` | sensor | `diagnostics.psram_free`, bytes |
| `sensor.<panel>_loop_time` | sensor | `diagnostics.loop_time`, milliseconds |
| `sensor.<panel>_http_ms` | sensor | `diagnostics.http_ms`, milliseconds |
| `sensor.<panel>_parse_ms` | sensor | `diagnostics.parse_ms`, milliseconds |
| `sensor.<panel>_display_fps` | sensor | `diagnostics.display_fps`, hertz |
| `sensor.<panel>_display_desyncs` | sensor | `diagnostics.display_desyncs`, count |
| `sensor.<panel>_display_flushes` | sensor | `diagnostics.display_flushes`, count |
| `sensor.<panel>_display_jitter_us` | sensor | `diagnostics.display_jitter_us`, microseconds |
| `sensor.<panel>_reset_reason` | sensor | `diagnostics.reset_reason`, text |
| `sensor.<panel>_push_state` | sensor | Whether Home Assistant pushes to the panel, and what is missing when it does not; worked out from `push_key` |

A client that does not report a block gets none of the entities that read it,
rather than a row of sensors that are unavailable for the life of the
installation.

`<client>` is the panel device for a panel's config sensor and the source
device for a source's.

The state of every sensor above is the constant string `ok`. All data is in
the attributes, because a Home Assistant state is limited to 255 characters.

### Queue sensor attributes

```json
{
  "data": "{\"titles\":[…],\"artists\":[…],\"queue_ids\":[…],\"current_index\":0,\"count\":50}",
  "count": 50
}
```

`data` is a **JSON string**, not an object. It is serialized compactly with
`ensure_ascii=False`, so it is UTF-8 and Unicode track names survive.

Inside `data`:

- `titles`, `artists`, `queue_ids` — parallel arrays, always the same length;
- `current_index` — index **within this window**, not the global queue index;
- `count` — length of the parallel arrays.

The window is `DEFAULT_QUEUE_WINDOW_SIZE` (50) entries starting up to
`DEFAULT_QUEUE_WINDOW_BEFORE` (5) entries before the current item. A client must
never assume the window starts at the beginning of the queue, and must handle
`count == 0`.

### Playlists sensor attributes

```json
{
  "names": ["…"],
  "uris": ["…"],
  "count": 12
}
```

Here the arrays are **real attributes**, not an encoded string. This asymmetry
with the queue sensor is deliberate history, not an accident: keep both shapes
until the contract version is raised. `names` and `uris` are parallel. Entries
whose name contains `(from library)` are filtered out by the integration. The
list is capped at `DEFAULT_PLAYLIST_LIMIT` (500), fetched in pages of 100.

### Config sensor attributes

A panel reads a registry of room entities. A source — the config entry bound
to a Music Assistant player — has no screen and no registry, and carries only
the three entities every client is pointed at. The panel payload is:

```json
{
  "profile": "t560",
  "entity_limit": 100,
  "player": "media_player.kitchen",
  "queue": "sensor.controller_queue",
  "playlists": "sensor.controller_playlists",
  "entities": [
    {
      "rid": "a3f1c92d",
      "entity": "light.desk_lamp",
      "name": "Desk lamp",
      "domain": "light",
      "controls": ["toggle", "brightness", "color_temp"],
      "min_kelvin": 2200,
      "max_kelvin": 6500
    }
  ],
  "revision": 2098342174,
  "contract_version": 9,
  "skin_select": "select.kitchen_tablet_player_skin",
  "player_playing": true,
  "settings": {
    "poll_interval_ms": 1000,
    "playlist_poll_interval_ms": 60000,
    "screen_off_seconds": 30,
    "screen_off_while_playing": false,
    "player_skin": "cassette"
  },
  "theme": {
    "color_arc": "#1a1a35",
    "color_arc_indicator": "#00cfff",
    "color_decoration": "#00cfff",
    "color_title": "#ffffff",
    "color_artist": "#5588cc",
    "color_volume": "#334466",
    "color_buttons": "#00cfff",
    "color_flat_controls": "#d8dce6",
    "opacity_album_art": 255,
    "opacity_arc": 255,
    "opacity_decoration": 153,
    "opacity_buttons": 153
  },
  "commands": {
    "display": {"state": "off", "at": 1756800000000},
    "brightness": {"value": 60, "at": 1756800000100},
    "restart": {"at": 1756800000200},
    "page": {"value": "room", "at": 1756800000300}
  }
}
```

A source publishes the three entities and nothing else:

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

Real attributes, not an encoded string. Rules a client must follow:

- `player`, `queue`, and `playlists` are the controller entities this client
  reads. They are here so that a client needs no entity ID of its own: a URL,
  a token, and its own identifier are enough to bootstrap. A payload in which
  any of them is empty is not yet usable and must be retried, not cached.
- `entities` and `entity_limit` are sent **only to panels**. A source carries
  neither, exactly as it carries neither `settings` nor `commands`. There is
  no second room-control block: `slots` and `slot_count` were removed in
  version 9 along with the only client that read them.
- In `entities`, `entity` is always the **real entity**. There are no proxy
  entities anywhere in this contract any more; see **Registry entries** below.
- `controls` uses the closed vocabulary `toggle`, `brightness`, `color_temp`,
  `target_temperature`, `percentage`, `position`, `stop`. An unknown value
  must be ignored, not treated as an error, so that a future control can be
  added without breaking released clients — `percentage` itself was added
  after both panels shipped and without moving this document's version.
- `min_kelvin` and `max_kelvin` are present only when `controls` contains
  `color_temp`.
- `min_temp`, `max_temp` and `target_temp_step` are present only when
  `controls` contains `target_temperature`.
- `percentage_step` is present only when `controls` contains `percentage`,
  and only when the fan reports a useful whole-percent step; a client that
  finds it absent sweeps a percent at a time.
- `revision` is a checksum of the rest of the payload, not a counter. Equal
  values mean an unchanged configuration; any change produces a different
  value. A client uses it to skip a re-layout, never to order versions.
  `entities` is inside it, because the registry is layout. `contract_version`
  is deliberately outside it: the protocol number is not layout, and folding
  it in would restart every panel in a house to redraw a room page that did
  not move.
- `skin_select` is the entity ID of this panel's *Player skin* select, and is
  sent **only to panels**, and only to one whose profile draws more than one
  skin. It is the single entity in the payload a client **writes** rather than
  reads: a panel that offers a skin picker on the device calls
  `select.select_option` on it and changes nothing locally, so Home Assistant
  stays the owner of the value and the new skin arrives back the ordinary way,
  in `settings.player_skin`. It is outside `revision` for the same reason
  `contract_version` is: which entity holds the skin is not layout. A client
  that finds it absent simply has no local skin picker to offer.
- `player_playing` says whether the entity named in `player` is playing, and is
  sent **only to panels**. It is `true` while that entity's state is `playing`
  and `false` for everything else: paused, idle, unavailable, or an entity that
  does not exist. It is here and not only on the player because a client polls
  the player on the pages that draw it, while its screen timeout runs on all of
  them, and this payload is the one read on all of them. The sensor is written
  when the value changes and not on any other change of the player, so volume,
  position and a new title cost a client nothing. It is outside `revision`, or
  every pause would rebuild the room page. It is for the timeout: a client goes
  on drawing the player page from the player itself. Absent means an integration
  from before the key, and a client then goes by whatever it knows of the player
  on its own.
- `contract_version` is the version of this document the integration
  implements. It is sent to every client, panel or not, so that a client can
  see whether the other half of the contract is behind it. An absent value
  means an integration older than the version that introduced the field —
  see **Version compatibility** below.
- A client must cache the last payload it read and start from that cache when
  Home Assistant is unreachable at boot. The paired ESP32 firmware keeps the
  entity IDs it learned, its settings and its theme in flash for exactly this
  reason, and must not treat a missing config sensor as fatal.
- `settings`, `theme` and `commands` are **optional and only sent to panels**.
  All three are absent for a source, which applies nothing at runtime. A
  client that does not understand a block ignores it, and a client that
  understands only some of a block applies what it knows and ignores the
  rest.
- `theme` is what a client draws its player page with; see **Panel theme**
  below. It is outside `revision` for the same reason `settings` is: a colour
  is restyled onto widgets that already exist, and folding it into the
  checksum would rebuild the room page to change the colour of a progress
  ring.

### Registry entries

`entities` is a panel's room controls, and since version 9 the only shape a
room control has. It is an ordinary list: a user adds as many entities as the
client profile allows, in any of the groups below, and removes them again.

```json
{
  "rid": "a3f1c92d",
  "entity": "light.desk_lamp",
  "name": "Настільна лампа",
  "icon": "desk-lamp",
  "domain": "light",
  "controls": ["toggle", "brightness", "color_temp"],
  "min_kelvin": 2200,
  "max_kelvin": 6500
}
```

- `rid` is **eight lowercase hex characters** and is the identity of the
  registry element, not of the entity behind it. It is minted when the element
  is created, never changes for as long as the element exists, and is never
  reused after one is deleted. A device that lets a user arrange its own grid
  stores `rid`, never `entity`: a Home Assistant entity ID is renamed by the
  user at will, and a layout keyed on one would scatter the next time somebody
  tidied their entity IDs. Two elements in one payload never share a `rid`.
- `entity` is the **real entity**, addressed directly with the ordinary Home
  Assistant service calls for its domain. There is no proxy. Both panels learn
  entity IDs at runtime and never needed one, and a registry with no upper
  bound would otherwise create an unbounded number of extra entities in Home
  Assistant. Entity IDs still come from the registry and are still
  per-installation: never hardcode one.
- `name` is what the tile says. It is the label the user typed, or the
  entity's `friendly_name` when they typed none, and it is UTF-8: Cyrillic and
  every other script survive intact. Only the name in force travels: a client
  is not told which of the two it is looking at, because sixty-four elements
  times two names is a payload the paired ESP32 reads out of a fixed buffer
  for a distinction nothing draws. See **Display names** below.
- `icon` is the catalog identifier of the picture the tile draws, and it is
  **absent when the user chose none**, which is every element until somebody
  chooses one. A client that does not know the key ignores it and draws what
  it drew before; a client that does draws the picture and falls back to its
  own artwork when it cannot. It is a name and never a position: the catalog
  may be reordered, added to or shortened without moving anybody's icon. See
  **Card artwork** below.
- `domain` is the Home Assistant domain of `entity`, repeated here so that a
  client can pick a card without parsing the entity ID. It is one of the group
  domains below. **A client that cannot draw a domain ignores that element**,
  exactly as it ignores a control it does not know, so a group added later
  cannot break a client already in the field.
- `controls` is the closed list `slots` uses, plus the values only a
  registry element can carry: `toggle`, `brightness`, `color_temp`,
  `target_temperature`, `percentage`, `position`, `stop`. It is resolved by
  the integration from the target's capabilities. A client renders from it and
  never parses `supported_color_modes` or `supported_features` itself. As of
  this version `light`, `switch`, `climate`, `cover` and `fan` produce
  controls; `weather` and `sensor` are carried with an empty list and drawn
  as a reading rather than a control — see **Weather blocks** and **Sensor
  blocks** below — as is any domain that is no longer a group.
- `min_kelvin` and `max_kelvin` appear only when `controls` contains
  `color_temp`.
- `min_temp`, `max_temp` and `target_temp_step` appear only when `controls`
  contains `target_temperature`. See **Climate cards** below.
- `percentage_step` appears only when `controls` contains `percentage`. See
  **Fan cards** below.
- The order of the list is the order to render in. It is the group order in
  the table below, and within a group the order the user added them.

`entity_limit` is how many elements the profile allows in total, across every
group. It is per client, because the limits answer different questions: the
tablet's registry never travels into a firmware image, and the ESP32's does.
An ESP32's is also the number of cells in its room grid, which is why its two
boards differ: 8 x 8 on the square display, and 10 x 6 or 6 x 10 on the
4.3-inch one.

| Client | `entity_limit` |
| --- | --- |
| T560 panel | 100 |
| ESP32-S3 panel | 64 |
| ESP32-S3 panel 4.3" | 60 |
| Source | — (not a client; it has no registry) |

The groups, in payload order:

| Group | `domain` | Cards in this version |
| --- | --- | --- |
| Lights | `light` | yes |
| Switches | `switch` | yes |
| Fans | `fan` | yes, added after version 9 without moving it |
| Climate | `climate` | yes, since version 7 |
| Covers | `cover` | yes, in version 7 |
| Weather | `weather` | yes, as a reading |
| Sensors | `sensor` | yes, as a reading |

The table describes the contract vocabulary, not a requirement that every
client draw every domain. A client ignores a domain it cannot draw, so the
T560 and paired ESP32 may implement different subsets while both speak the
same contract version. The `fan` group is the current example of the rule
that a group may be added without moving the version: a client built before
it never sees a `fan` element, because nobody running that client could have
added one.

### Display names

A registry element carries the name its tile shows. Until now nothing wrote
it: the field existed, the payload carried it, and every flow left it empty,
so a tile was named after its Home Assistant entity and there was no other
possibility. A panel that hosts its own layout editor can now set it through
the **Card appearance endpoint** below.

The rules, and they are the integration's rather than any client's, because
the integration is what stores the value:

- it is **UTF-8 and every script is accepted**. Cyrillic, Greek, CJK and emoji
  are ordinary names, and one survives a save, a restart and a restore
  unchanged;
- leading and trailing whitespace is **trimmed**, so a field cleared by typing
  a space is a field that was cleared;
- **an empty name means "use the Home Assistant entity's own name"**. That is
  the one value with a meaning of its own, and it is what makes the field
  clearable without a second control. An element whose name is empty follows
  its entity through a rename, exactly as it did before names could be set;
- **control characters are refused**, not stripped. A newline in a tile label
  is somebody pasting the wrong thing;
- the length is bounded at **64 characters** — characters, not bytes, so a
  Cyrillic name may be exactly as long as a Latin one. The bound exists
  because the paired ESP32 holds the whole registry in RAM and reads it out of
  a fixed response buffer.

Setting a display name **never renames the Home Assistant entity**. The
entity keeps its own name, its own entity ID and its own registry row, and a
person who wants those changed changes them where Home Assistant keeps them.

### Climate cards

New in version 7, and the whole of what that version adds. A `climate`
element is resolved the way a `light` is: the integration reads the
thermostat's capabilities and sends the controls a card may draw, and a
client never inspects `supported_features` itself.

```json
{
  "rid": "7c41b8e0",
  "entity": "climate.hall",
  "name": "Hall",
  "domain": "climate",
  "controls": ["toggle", "target_temperature"],
  "min_temp": 7,
  "max_temp": 35,
  "target_temp_step": 0.5
}
```

Each control is claimed only on evidence, and either may be absent:

- **`toggle`** means the thermostat can be turned off and on again. It is
  claimed when the entity lists `off` among its `hvac_modes`, which is what
  Home Assistant's own `climate.turn_off` acts on, or when it sets both the
  `TURN_ON` and `TURN_OFF` feature bits itself. `toggle` is the same value,
  with the same meaning, that a light or a switch carries; it is not new and a
  client already honours it.
- **`target_temperature`** means the entity has a **single** setpoint. An
  entity that offers only a high and a low — `TARGET_TEMPERATURE_RANGE` and
  not `TARGET_TEMPERATURE` — gets no setpoint control at all, because there is
  no one number a card could move and writing the wrong field would be worse
  than drawing nothing.

The three bounds:

- they are **unitless numbers**, in whatever unit the entity itself reports.
  Home Assistant converts nothing here and the payload names no unit, because
  a unit is not a capability: a client draws a bare degree sign and the number
  it was given. A client must not assume Celsius;
- `target_temp_step` is what one press or one notch moves the setpoint by. It
  is never zero;
- `max_temp` is always greater than `min_temp`. Where the entity reports a
  range that is not, the integration substitutes Home Assistant's own
  defaults rather than sending an inverted one.

What a client draws is its own business, and the two panels differ:

| Client | Tap | Beyond a tap |
| --- | --- | --- |
| T560 panel | `toggle` | The setpoint on the same sheet the brightness of a light uses |
| ESP32-S3 panel | `toggle` | A long press sweeps the setpoint, as it sweeps brightness for a light |

Both panels also **show** the room temperature the thermostat reports, which
needs nothing from this document: it is an ordinary attribute of the entity a
client already polls.

A card an element gives no `target_temperature` still draws and still
toggles. A card whose element gives neither control is drawn as a reading
rather than a control, which is the honest thing to show for a thermostat
this integration can offer no action on.

### Cover cards

Part of version 7. A `cover` element is resolved the way a `climate` one is:
the integration reads the cover's feature bits and sends the controls a card
may draw, and a client never inspects `supported_features` itself.

```json
{
  "rid": "3f9a01cd",
  "entity": "cover.living_blind",
  "name": "Blind",
  "domain": "cover",
  "controls": ["toggle", "position", "stop"]
}
```

A cover carries **no bounds**. Unlike a setpoint, a position is a percentage
by definition: 0 is shut and 100 is fully open, in every house and every unit
system, so there is nothing to send alongside the control.

Each control is claimed only on evidence, and any of them may be absent:

- **`toggle`** means the cover can be both opened and closed. It is claimed
  only when the entity sets **both** the `OPEN` and `CLOSE` feature bits,
  because `cover.toggle` decides between the two from the current state: a
  cover that can only be opened would be given a control that works once and
  is then refused. `toggle` is the same value with the same meaning that a
  light, a switch or a thermostat carries; it is not new.
- **`position`** means the entity sets `SET_POSITION` and a card may ask for
  any percentage. A cover without it still opens and closes; it simply has no
  half way.
- **`stop`** means the entity sets `STOP`. It is the one control this card
  type needed that no other has: a blind travels for seconds and is stopped
  part way on purpose, which no percentage can express on a cover that reports
  no position at all.

How far open the thing currently is, `current_position`, is **state and not a
capability**: it is an ordinary attribute of the entity, it changes while the
cover is simply being used, and it is therefore not in the payload. A client
that can ask Home Assistant for the entity reads it the way it already reads
a lamp's brightness or a room's temperature; a client that cannot reads it
out of **Room states**, where it travels beside the cover's state for exactly
the reason that block exists.

What a client draws is its own business, and the two panels differ:

| Client | Tap | Beyond a tap |
| --- | --- | --- |
| T560 panel | `toggle` | The percentage on the sheet a light's brightness uses, and a STOP button beside it |
| ESP32-S3 panel | `toggle` while the cover is still, `stop` while it is moving | A long press sweeps `position`, sent once on release |

A card whose element gives no `position` still draws and still toggles, and a
card that gives none of the three is drawn as a reading rather than a
control — the honest thing to show for a cover this integration can offer no
action on.

### Fan cards

Added after version 9, and without moving the version: `fan` is a new group
and `percentage` a new control name, and both are covered by the additive
rules above — a client built before them never sees a `fan` element. A `fan`
element is resolved from the fan's feature bits the way a `cover` one is, and
a client never inspects `supported_features` itself.

```json
{
  "rid": "1a2b3c4d",
  "entity": "fan.ceiling",
  "name": "Ceiling fan",
  "domain": "fan",
  "controls": ["toggle", "percentage"],
  "percentage_step": 33
}
```

- **`toggle`** is **unconditional** for a fan. Every `fan` entity implements
  turn-on and turn-off, and `homeassistant.toggle` calls whichever the state
  asks for. There is no fan that starts but will not stop, the way a cover
  can be openable but not closable, so nothing gates it — and a fan that
  users exposed as a `switch` until now toggled with no speed control at all,
  which is the case that must keep working.
- **`percentage`** means the entity sets the `SET_SPEED` feature bit and a
  card may drag any speed from 0 to 100. A fan without it runs at one speed,
  and a card that drew a slider would be moving a number Home Assistant has
  nowhere to send. It is a sweep like `brightness`, and the service behind it
  is `fan.set_percentage`.
- **`percentage_step`** is the only metadata, and it is optional. It is a
  whole-percent step the fan's speeds sit on — a three-speed fan reports 33 —
  present only beside a `percentage` control and only when the fan reports a
  useful one. A client that finds it absent sweeps a percent at a time, the
  way it does a lamp's brightness. Like the setpoint bounds it carries no
  unit and needs none: a speed is a percentage by definition.

Preset modes, oscillation and direction are **not** in this contract. They
are neither a toggle nor a single swept value, so neither panel has a gesture
for them; a fan that supports them alongside a speed resolves exactly as if
they were absent, and one that supports only them is a plain `toggle`.

How fast the fan is running, `percentage`, is **state and not a capability**,
exactly like a cover's `current_position`: it is an ordinary attribute that
moves while the fan is simply being used, so it is not in the payload. A
client that can ask Home Assistant for the entity reads it directly; a client
that cannot reads it out of **Room states**, where it travels beside the
fan's state.

| Client | Tap | Beyond a tap |
| --- | --- | --- |
| T560 panel | `toggle` | The speed on the sheet a light's brightness uses |
| ESP32-S3 panel | `toggle` | A long press sweeps `percentage`, sent once on release |

A card whose element gives no `percentage` still draws and still toggles: it
is the fan a `switch` card always was, now in its own group and with its own
artwork.

### Weather blocks

A `weather` element carries an empty `controls` list, because there is
nothing to act on: no new control name is introduced and no field is added
to the payload.

```json
{
  "rid": "9d2e7a41",
  "entity": "weather.home",
  "name": "Home",
  "domain": "weather",
  "controls": []
}
```

The condition is the entity state itself (`sunny`, `partlycloudy`, ...),
and the temperature and humidity are ordinary attributes of the entity a
client already polls. A client reads them the way it already reads a lamp's
brightness or a room's temperature, and draws the temperature with a bare
degree sign: the payload names no unit, because a unit is not a capability.

Where the card is large enough, the block lists the coming days beneath the
current reading — weekday columns with the high and the low, high/low
curves and precipitation bars where they fit, plain rows where only they
do, as many as fit. The days come from the `weather.get_forecasts`
service, which each client asks itself no oftener than every half hour:
slow-moving data needs no faster poll, and the payload carries none of it,
so this adds no field and no version.

What a client draws is its own business, and the two panels differ:

| Client | Tap | Beyond a tap |
| --- | --- | --- |
| T560 panel | Nothing; the block is a reading, not a button | Nothing; it never opens the adjustment sheet |
| ESP32-S3 panel | Nothing; the block is a reading, not a button | Nothing; a long press moves no value |

A block whose entity reports no temperature still draws and still reads:
it says the condition alone, or the humidity alone, rather than nothing.

### Sensor blocks

A `sensor` element carries an empty `controls` list, because there is
nothing to act on: no new control name is introduced and no field is added
to the payload.

```json
{
  "rid": "b71f0c2e",
  "entity": "sensor.kitchen_temperature",
  "name": "Kitchen",
  "domain": "sensor",
  "controls": []
}
```

The value is the entity state itself (`21.5`, `on`, ...), and the unit is the
ordinary `unit_of_measurement` attribute of the entity a client already
polls. A client reads them the way it already reads a lamp's brightness or
a room's temperature, and draws the value followed by the unit where one is
reported — `21.5 °C` — and the bare value where none is.

What a client draws is its own business, and the two panels agree:

| Client | Tap | Beyond a tap |
| --- | --- | --- |
| T560 panel | Nothing; the block is a reading, not a button | Nothing; it never opens the adjustment sheet |
| ESP32-S3 panel | Nothing; the block is a reading, not a button | Nothing; a long press moves no value |

A block whose entity reports `unavailable` or `unknown` still draws: it says
the name alone, rather than nothing. A tap on it acts on nothing, it never
shows a pressed state, and it never opens the adjustment sheet.

### What version 9 breaks

Two things, and both only where the classic ESP32 firmware was involved.

- **`firmware/media-controller.yaml` no longer exists.** It was built on
  `platform: homeassistant` sensors and `homeassistant.service` calls, which
  is the ESPHome integration by construction, so it could not be carried into
  a version whose whole point is that the integration is not needed. A device
  on it keeps running exactly as it is — nothing reaches out and stops it —
  but it is no longer maintained and its `packages:` reference stops
  resolving once the file is gone from the branch it points at. The way
  forward for that hardware is the same web installer a new panel uses: it is
  the same ESP32-S3-4848S040, and the factory image turns it into a paired
  panel. See **the web installer** in
  [ESP32_PAIRED_CONTROLLER.md](ESP32_PAIRED_CONTROLLER.md).
- **`slots`, `slot_count` and the proxy entities are gone.**
  `light.<source>_slot_<n>` and `switch.<source>_slot_<n>` are deleted from
  the entity registry the first time a source entry loads on this version,
  the same way a panel's were in version 6. Anything that referenced one — an
  automation, a script, a dashboard card — must be pointed at the real entity
  instead. The stored `slots` block is deleted from the config entry with
  them; the entry keeps its identity, its title and the Music Assistant
  player it is bound to.

A panel that was flashed with the classic firmware also loses the room
controls it drew, because those *were* the proxies. After reflashing, the same
entities are chosen again on the panel itself, as registry elements, and are
then drawn on a grid the user arranges rather than on four fixed buttons.

Nothing else moves. Every entity `media_controller` owns keeps its unique ID
and its entity ID, and no panel has to be re-paired.

### What version 6 breaks

Only panels, and only their room controls.

- **A panel's slots are gone and are not migrated.** The room controls of a
  T560 or a paired ESP32 have to be chosen again, in the panel's options. The
  entry keeps its identity, its token, its pairing and every other entity it
  owns; nothing has to be re-paired and nothing has to be reflashed to be
  configured again.
- **A panel's proxy entities are deleted.** `light.<panel>_slot_<n>` and
  `switch.<panel>_slot_<n>` are removed from the entity registry the first
  time the panel entry loads on this version. Anything that referenced one —
  an automation, a script, a dashboard card — must be pointed at the real
  entity instead, which is what the panel now addresses too.
- **A panel is no longer sent `slots`.** A panel build older than version 6
  reads a payload with no `slots` key and shows no room controls at all. Home
  Assistant raises the repair issue described under **Version compatibility**,
  and the remedy is the ordinary one for that panel: rebuild and deploy the
  tablet application, or install the ESP32 again from ESPHome Device Builder.

Nothing about the classic ESP32 controller changed at the time. Version 9
removed it, and its slots and proxies with it.

### Panel settings

`settings.screen_rotation` is an optional integer in clockwise degrees relative
to the normal display orientation: T560 accepts 0 and 180; paired ESP32 accepts
0, 90, 180 and 270. The `Screen rotation` configuration select stores the desired
value across Home Assistant restarts. Missing or invalid values leave the client
orientation unchanged. Older clients ignore this additive field (contract 7).
Clients rotate touch coordinates together with the display and preserve the
wake-touch guard.

On a display that is not square the angle is also the choice between two
layouts, and there is no second setting for that. The normal orientation of the
ESP32-S3 panel 4.3" is landscape, so 0 and 180 draw its 800 x 480 layout and 90
and 270 its 480 x 800 one. Which widgets go where, and that a person's room
cards are arranged separately for each, is the client's own business and
appears nowhere in this payload.

`settings` is a desired configuration, not an event: the newest payload simply
wins, and a client adopts it without acknowledging it. It is what used to be
edited in `config.ini` over SSH.

| Key | Unit | Range |
| --- | --- | --- |
| `poll_interval_ms` | milliseconds | 500 – 30000 |
| `playlist_poll_interval_ms` | milliseconds | 10000 – 3600000 |
| `screen_off_seconds` | seconds | 0, or 5 – 3600 |
| `screen_off_while_playing` | boolean | `true`, `false`, or absent |
| `player_skin` | name | the client's own, or absent |
| `screen_rotation` | clockwise degrees | T560: 0, 180; ESP32-S3 panel and ESP32-S3 panel 4.3": 0, 90, 180, 270; or absent |

Home Assistant clamps every value before it sends one; a client clamps again
rather than trusting the payload. `screen_off_seconds` is 0 for never.

Both panels apply `screen_off_seconds`. The paired ESP32 did not until
version 9, because a *Screen Timeout* number on its own ESPHome device owned
the value and had a narrower range; that number is gone and this is the only
owner left.

#### Screen off while playing

`screen_off_while_playing` decides whether that timeout may turn the display
off while music plays. `true` means it works during playback exactly as it does
in silence; `false` means it does not turn the display off while music is
playing.

The rule is the same on every client:

- with `false`, the timeout is counted from the last activity **or from the
  last moment music was playing, whichever is later**. Pausing therefore gives
  the full timeout, and the gap between two tracks, in which a player may report
  `idle` for a moment, does not turn the display off;
- with `true`, only activity counts.

Whether music is playing is `player_playing`, above. A client that also reads
the player itself may use that as well, because it can be the quicker of the
two. Whichever spoke last is believed, and a config payload identical to the
one before it has spoken too: a client that skips those still reads this one
key from them.

**When Home Assistant is lost, the last answer stands until the next payload**,
on every client. If music was playing at that moment and the setting is
`false`, the display stays on until Home Assistant answers again, even if the
music has stopped in the meantime, because the client cannot know that it has.
It does not assume so after a while either: that would turn the display off
during playback whenever Home Assistant restarts. If music was not playing, the
timeout runs as usual.

What the setting does not do:

- it governs the inactivity timeout and nothing else. A Power button, the
  `display` command and any other explicit request turn the display off while
  music plays, whatever this says;
- it never turns a dark display on, neither when it changes nor when music
  starts;
- with `screen_off_seconds` 0 there is no timeout, so it changes nothing.

**Absent is not a default** here either. It means nobody has chosen, and the
client keeps doing what it did before the key existed, which is not the same
thing on every client:

| Client | While the key is absent |
| --- | --- |
| T560 panel | as `true`: the timeout works, playing or not |
| ESP32-S3 panel, ESP32-S3 panel 4.3" | as `false`: the display stays on while music plays |

Both intervals are the rate at which a payload is re-read *while the page that
draws it is the page on screen*. `poll_interval_ms` still paces the config
sensor whatever is showing, because that payload has no page of its own;
`playlist_poll_interval_ms` applies only behind the playlists page, which also
fetches once when it opens. A client that is showing the room page is not
reading playlists at any interval. See **Request only what the active page
draws** under **Refresh timing**.

`player_skin` names which of its layouts a client draws. The vocabulary is
**the client's own**, because the layouts are: the tablet has two and the
ESP32 three, and neither would know what to do with the other's names. Home
Assistant keeps the list on the client profile and offers only the names the
client it is talking to actually draws.

| Client | Names | What a name selects |
| --- | --- | --- |
| T560 panel | `modern`, `cassette` | The whole interface — player page, navigation bar and room controls alike |
| ESP32-S3 panel, ESP32-S3 panel 4.3" | `classic`, `minimal_ring`, `cover_card` | Which of the three home layouts the firmware shows |
| Source | — | Not a panel; it is sent no `settings` block at all |

Three rules make that workable across versions:

- **Absent is not a default.** A payload that does not carry `player_skin`
  means nobody has chosen, and the client keeps whatever it falls back to on
  its own — `config.ini` on the tablet, a value kept in flash on the ESP32.
  A client must not read an absent key as a request for its first
  layout, or an unconfigured Home Assistant would silently overrule the
  device's own file.
- **An unknown name is a choice that cannot be honoured.** A client draws its
  own default rather than nothing, so a layout added to the integration
  reaches a device already in the field as a name it has never heard of and
  changes nothing there.
- **The list is open.** Adding a layout to a client means adding its name to
  that client's profile and teaching that client to draw it. No other client
  is affected, and neither is this table's shape.

Both panels also show a **picture of each layout** in the editor they serve,
because a name says nothing about one. Those pictures are the client's own
business and appear nowhere in this document: they never cross the boundary
this file describes. Each is a static asset the client carries, one per name
in the table above, and a name with no picture is still offered. See
`clients/t560/README.md` and `docs/ESP32_PAIRED_CONTROLLER.md`.

`config.ini` on the tablet keeps the same keys, and they are a **fallback, not
an override**: they decide only until the panel has read a payload carrying
`settings`, and again if the cache is lost.

### Panel commands

`commands` carries moments rather than messages, because nothing can be pushed
to a client that serves nothing. Every entry has an `at` field: milliseconds
since the epoch, on the Home Assistant clock.

A client keeps the newest `at` it has acted on for each command and applies one
only when the payload's `at` is **greater**. That is what makes a poll a safe
transport: a command is applied exactly once however often it is read, a client
that was asleep still sees the last one, and a restart command does not run
again on every boot.

| Command | Fields | Meaning |
| --- | --- | --- |
| `display` | `state` (`on`/`off`), `at` | Turn the backlight on or off |
| `brightness` | `value` (1 – 100), `at` | Set the backlight level |
| `restart` | `at` | Restart the client application |
| `page` | `value`, `at` | Show one of the client's pages |
| `update` | `version`, `at` | Install that firmware over the air |

Rules:

- a command that has never been issued is **omitted**, not sent as a zero;
- an unknown command name must be ignored, not treated as an error;
- an entry without a usable `at` must be ignored: it cannot be ordered;
- **on the first payload after starting, a client adopts every `at` without
  acting on it.** A command issued while the client was down has already been
  overtaken by events, and a restart that has happened must not happen again on
  every boot;
- `state` is `on` or `off`. Any other value is ignored.
- `brightness` is never sent to a client whose profile says its backlight only
  switches, because nothing in Home Assistant can issue it for that client.
  One that receives it anyway ignores it.
- `page` names a client page. **Which pages exist is the client's business**,
  so a client ignores a name it does not have rather than guessing at one.
  The pages of the T560 panel are `player`, `queue`, `playlists`, and `room`;
  Home Assistant offers exactly those and refuses any other before sending.
- `update` names a firmware version and **nothing else**. It carries no
  address, no digest and no credential, because the config sensor is an
  entity: its attributes are readable by every account in the installation
  and would be written to the recorder database. A client that acts on this
  command asks the firmware endpoint below for the rest, over a request that
  carries its own token. A client with no way to install a firmware — the
  T560 tablet, which is deployed over SSH — ignores it, exactly as it ignores
  any other command it does not implement. Home Assistant sends it only to
  clients whose profile says otherwise, so in practice a tablet never sees
  one.

How much of the payload a client uses depends on what it can change at
runtime, and since version 9 both maintained clients can change all of it:
each builds its whole room page from `entities` and resolves every entity ID
and service domain from the payload rather than while compiling.

### Panel theme

`theme` is how a panel's player page is coloured. It is optional, sent only to
panels, and every key in it is optional in turn: a panel applies the ones it
knows and keeps its own value for the rest.

Until version 9 these twelve values were ESPHome entities on the device's own
ESPHome device, which is to say they existed only for as long as the ESPHome
integration did. They are here because that is what makes the integration
removable — not because a colour belongs in a protocol.

| Key | Type | Range | What it colours |
| --- | --- | --- | --- |
| `color_arc` | colour | `#RRGGBB` | The progress ring's track |
| `color_arc_indicator` | colour | `#RRGGBB` | The progress ring's filled part |
| `color_decoration` | colour | `#RRGGBB` | The decoration circle behind the artwork |
| `color_title` | colour | `#RRGGBB` | The track title |
| `color_artist` | colour | `#RRGGBB` | The artist name |
| `color_volume` | colour | `#RRGGBB` | The volume label |
| `color_buttons` | colour | `#RRGGBB` | The transport buttons' border and glyphs |
| `color_flat_controls` | colour | `#RRGGBB` | The transport glyphs of the flat layouts, which reserve the accent for the progress indicator |
| `opacity_album_art` | integer | 0 – 255 | The album artwork |
| `opacity_arc` | integer | 0 – 255 | The progress ring |
| `opacity_decoration` | integer | 0 – 255 | The decoration circle |
| `opacity_buttons` | integer | 0 – 255 | The transport buttons' background |

Rules:

- a colour is exactly `#` followed by six hexadecimal digits. Home Assistant
  sends nothing else; a client that receives anything else ignores that one
  key rather than the block. Case is not significant;
- an opacity is an integer 0 – 255. Home Assistant clamps before sending and a
  client clamps again;
- **a client stores what it applied.** The theme has to survive a reboot and a
  Home Assistant that is down, or a panel would come back grey until the first
  poll succeeded. The paired ESP32 keeps it in NVS beside the entity IDs it
  learned;
- an **absent block** means the same as an absent `player_skin`: nobody has
  chosen, and the client keeps what it has. It is not a request to return to
  any default;
- **which values a client has is the client's business.** A client that draws
  no progress ring ignores `color_arc` and is not in error, exactly as it may
  ignore a control it cannot draw. A client whose profile says it has no theme
  at all — the T560 panel, whose two skins carry their own palettes — is sent
  no block;
- `theme` is outside `revision`. Restyling is not layout.

## Discovery and pairing

Nothing below changes a payload or an entity, and no client has to do anything
differently than it did. It is written down because it is now a **two-sided**
surface: which way round pairing runs is decided by what a client advertises,
and a client that advertises the wrong thing is not merely undiscovered, it is
waited for forever.

### The discovery record

Every panel announces `_media-controller._tcp.local.` with three TXT records:

```text
panel_id   the client's stable identity, unique per device and never reused
profile    which kind of client it is: t560, esp32_s3_panel, esp32_s3_panel_43
name       what to call it in the setup form
```

`panel_id` is a MAC address on the ESP32 firmwares and a value the tablet
writes on its first run. It is the key of everything: the config entry's unique
ID, the status endpoint's ownership check, and the layout backup are all keyed
on it.

`profile` is stored when the panel is added and not read again, so **an
integration has to be new enough to know the name before the panel is added**.
One that does not know it falls back to the first profile it has, the T560
tablet's, and stores that: the panel is then sent a tablet's registry limit
and is offered no firmware, and upgrading the integration afterwards does not
change what was stored. Upgrade first; a panel already added too early is
removed and paired again. The upgraded integration says so itself, because the
panel reports a `board` and a tablet has none.

A client that polls for its token instead of being discovered sends no
`profile`, and its `panel_id` does not separate the two ESP32 boards: both use
a MAC address. The pairing form therefore asks, and the answer matters beyond
what the panel draws — it is what decides which board's firmware the panel is
offered.

### The port decides the direction

The **port** in the service record is the whole of the mechanism. It is not a
hint and there is no second service type and no fourth TXT key:

| Advertised port | What it means | Who does this |
| --- | --- | --- |
| `0` | The client serves nothing. Home Assistant holds an approved pairing and answers when the client polls for it. | The T560 panel |
| non-zero | The client serves a provisioning endpoint on that port. Home Assistant checks the code against the device and then posts the bootstrap to it. | The ESP32-S3 paired and factory firmware |

A client that advertises a port and does not answer on it is not refused: Home
Assistant falls back to waiting to be polled, because a device may simply still
be booting.

### What a client that advertises a port must serve

Three routes. They are the client's side of pairing, so a client that offers a
port offers all three and no variation on them.

A client **may** serve two more, described under **Panel push endpoint** below.
Those are optional, they are not part of pairing, and a client that serves none
of them is complete: it polls, which is what every client did before they
existed. Nothing else may be served on this port.

`GET /api/provision/info` — who this is. Answered always, paired or not, and it
carries nothing secret:

```json
{
  "panel_id": "aabbccddeeff",
  "profile": "esp32_s3_panel",
  "name": "Media Controller",
  "version": "0.4.0",
  "contract_version": 7,
  "paired": false
}
```

`POST /api/provision/verify` — is this the code on your screen. Body
`{"code": "123456"}`. `200` for yes; `403` for no; `409` when the client is
already paired; `429` when too many wrong codes have been offered; `503` when
the client has no code on screen yet.

`POST /api/provision` — here is everything you need. The same statuses, and the
same code checked again:

```json
{
  "code": "123456",
  "ha_url": "http://192.168.1.10:8123",
  "token": "<the panel's own long-lived access token>",
  "config_entity": "sensor.kitchen_panel_config"
}
```

`ha_url` is an **origin**: scheme and host, no path and no trailing slash. A
client must refuse anything else, because it appends its own paths to this
value. `config_entity` is the one entity ID a client is told; everything else
is read out of it. Both, and the token, are what the client keeps in
non-volatile storage, and all three must survive a reboot. `config_entity` is
the only one of them that can change afterwards without a new pairing: see
**The answer to a report** under **Panel status endpoint**.

Requirements on a client that serves these:

- **answer only while unpaired.** Once a token is stored, both `POST` routes
  refuse with `409`. Re-provisioning requires an explicit return to pairing
  state, which is what a revoked token or a reset produces;
- **count wrong codes.** Five closes the endpoint for at least five minutes;
- **compare the code in constant time**, and bound the request body and every
  field in it;
- **log nothing a caller sent.** The token is never printed at any level;
- **forget only the pairing** when a token stops being accepted. Network
  credentials are not part of this and must not be cleared with it.

### Where Home Assistant's own address comes from

The configured internal URL, through Home Assistant's own network helpers —
never a URL assembled from a listening address, which is wrong behind a proxy
and wrong again in a container. An installation with no internal URL is asked
for one during setup, as the last step rather than the first.

### What Home Assistant guarantees

- a token is minted only **after** the client has confirmed the code, so a
  mistyped code creates no credential and no Home Assistant user;
- a token that is minted and then cannot be delivered is **revoked**, and the
  panel is asked for a code again through the ordinary reauthentication
  prompt. Nothing orphaned is left behind;
- removing a panel revokes its token and its user, exactly as before.

## Panel status endpoint

`POST /api/media_controller/panel_status`

Home Assistant cannot ask a tablet anything, so a panel pushes what only it
knows. It reports on a change and at least once a minute; the entities above go
unavailable when nothing has arrived for three minutes.

The request is authenticated with the panel's own access token — the one it was
handed during pairing. Home Assistant accepts it only when the caller is the
Home Assistant user created for **that** panel, so one panel cannot write
another's battery level.

```json
{
  "panel_id": "t560_1a2b3c4d",
  "version": "0.3.1",
  "contract_version": 7,
  "page": "player",
  "uptime_seconds": 4210,
  "wifi_dbm": -53,
  "temperature_c": 31.5,
  "editor_url": "http://192.168.1.105:8730/",
  "push_key": "9f2c41ab7de05613c8a4021ff37bd9e5",
  "battery": {"available": true, "percent": 82, "charging": false},
  "display": {"available": true, "on": true, "brightness": 57},
  "diagnostics": {
    "heap_free": 142336,
    "heap_max_block": 65524,
    "heap_min_free": 118220,
    "heap_fragmentation": 54,
    "psram_free": 6291456,
    "loop_time": 38,
    "http_ms": 210,
    "parse_ms": 12,
    "display_fps": 30.4,
    "display_desyncs": 0,
    "display_flushes": 214,
    "display_jitter_us": 180,
    "reset_reason": "Software reset CPU"
  }
}
```

- `available` is what makes a field believable. A tablet with no battery, or
  one whose display state is unknown, sends `false` and the matching entities
  stay unavailable rather than reporting zero.
- `percent` and `brightness` are 0 – 100; anything else is discarded. Use -1
  for a backlight that exists but cannot be written by this session, and for
  one that has no level at all and only switches. A client decides the second
  from its own hardware, and still reports `on` as usual: `on` is what the
  backlight does, `brightness` is how far.
- Booleans must be real JSON booleans; `1` is not `true`.
- `http_ms` is the longest single HTTP exchange the client made since its
  last report, in milliseconds, and it is read beside `loop_time` rather than
  instead of it. A long loop says the client stopped; this says whether it
  stopped on the network. Zero is a real reading and means no request was made
  in the window, which is what a client being pushed to should report. Both
  are maxima over the window rather than averages, and both are reset when
  reported: an average hides the one exchange that took two seconds, and that
  exchange is the whole question.
- `display_fps`, `display_desyncs`, `display_flushes` and
  `display_jitter_us` describe a display the client refreshes itself out of
  its own memory, and a client whose screen is refreshed by hardware it does
  not manage omits all four. They are a window measurement like `http_ms`:
  reset when reported, so each one covers the interval since the last report
  rather than the whole uptime.

  `display_desyncs` is the one worth an alert. It counts the frames whose
  transfer had to be restarted, and on a panel that composes its own picture
  in RAM a restarted transfer is a frame drawn from the wrong offset — the
  image visibly jumping and settling. Zero is the healthy reading and the only
  one; a steady handful per minute is the symptom a person describes as the
  screen twitching. `display_jitter_us` says how close the client came to that
  on the frames that survived: the hardware frame period is constant, so all
  of the spread is the client being late to service the display, and a figure
  approaching one frame period means it is late by an entire frame.
  `display_fps` is measured rather than declared — a client that divides a
  clock to make its pixel clock does not get the frequency it asked for — so
  it is the only honest answer to what a timing change bought.
  `display_flushes` counts the regions the client copied into its display, and
  it is there to be read against `display_desyncs`: a window with desyncs and
  no flushes in it did not get them from anything the client drew, which is
  the first fork in the road when chasing one.

- `push_key` says that this client serves the push routes and what it wants
  on them. It is the client's own secret, minted by the client, and it is the
  only thing that makes Home Assistant push rather than leave the client
  polling — there is no version test for the capability. A client that serves
  no push routes omits it. It must be hex, at most 64 characters, and it must
  be repeated in **every** report: that is the only channel it travels on, so
  a Home Assistant restored from an older backup has no other way back to the
  current one. It must survive a reboot, and it must be replaced when the
  client is paired again.
- `version` sets the software version on the panel's Home Assistant device.
  It is a release number and answers a different question from
  `contract_version`: it says when the build shipped, not what it
  understands.
- `contract_version` is the version of this document the panel implements.
  It is optional in the sense that an older panel does not send one, and an
  absent value is read as "older than the integration" rather than as an
  error — see **Version compatibility** below.
- `board` is the hardware the firmware was built for: `esp32-s3-4848s040` or
  `waveshare-s3-touch-lcd-4.3`, the same slugs the firmware manifest and the
  release index use. Both ESP32 panels send it, in every report. The T560 panel
  runs no published firmware and sends none, which is why the example has none.
  It is read as untrusted input: lower-case letters, digits, `.`, `_` and `-`,
  at most 64 characters. A value of any other shape is taken for a board nobody
  has and never for an absent one, because absent has a meaning of its own.
  Home Assistant compares it with the panel's profile and chooses no image by
  it. See **The board a panel reports**.
- `page` is the page the client is showing, from the same closed list the
  `page` command takes. A name Home Assistant does not offer is dropped, so
  the select entity never holds an option it does not have.
- `uptime_seconds` is how long the **application** has been running, not the
  tablet. Home Assistant turns it into the moment it started, and republishes
  that only when it moves by more than 15 seconds — otherwise rounding alone
  would keep nudging it.
- `wifi_dbm` (-120 – 0) and `temperature_c` (-50 – 150) are optional. A panel
  omits either where the hardware has none, and the matching sensor stays
  unavailable. Neither is worth a report of its own: send them with whatever
  report is already going.
- `diagnostics` is optional and reports how the client's own runtime is
  doing. Every key inside it is optional in turn: a client sends the ones it
  can measure and omits the rest, and an entity is created in Home Assistant
  only for a client whose profile says it reports them at all — a client that
  would never send the block gets no permanently unavailable sensors. Like
  `wifi_dbm`, none of it is worth a report of its own: send it with whatever
  report is already going.

  | Key | Unit | Range | Meaning |
  | --- | --- | --- | --- |
  | `heap_free` | bytes | 0 – 33554432 | Free heap now |
  | `heap_max_block` | bytes | 0 – 33554432 | Largest single free block; the gap between this and `heap_free` is fragmentation |
  | `heap_min_free` | bytes | 0 – 33554432 | Lowest free heap since the device started |
  | `heap_fragmentation` | percent | 0 – 100 | How fragmented the heap is |
  | `psram_free` | bytes | 0 – 67108864 | Free PSRAM |
  | `loop_time` | milliseconds | 0 – 60000 | The **longest single** main-loop iteration in the last measuring interval, not an average |
  | `http_ms` | milliseconds | 0 – 60000 | The **longest single** HTTP exchange since the last report |
  | `parse_ms` | milliseconds | 0 – 60000 | The **longest single** application of a payload since the last report |
  | `display_fps` | hertz | 0 – 240 | Measured refresh rate of the client's own display over the window since the last report |
  | `display_desyncs` | count | 0 – 100000 | Frames in that window the display's transfer had to be restarted in |
  | `display_flushes` | count | 0 – 1000000 | Regions the client copied into its display in that window |
  | `display_jitter_us` | microseconds | 0 – 1000000 | Spread between the longest and the shortest frame in that window |
  | `reset_reason` | text | at most 64 characters | Why the device last restarted |

  A value outside its range, of the wrong type, or negative is discarded and
  read as "not reported", exactly as `percent` is. `reset_reason` is carried
  over from the previous boot and does not change until the next one, which is
  what makes the uptime sensor beside it worth reading with it.
- `editor_url` is where the layout editor this panel serves on its own
  hardware answers, and it becomes the link on the panel's Home Assistant
  device page. It is reported rather than worked out by Home Assistant,
  because only the client knows the port it bound and which of its own
  interfaces is routable. It is optional in both directions: a panel that
  serves no editor — a tablet with `web_port=0`, a client that has none —
  omits it, and the link is then taken off the device rather than left
  pointing at a port nothing answers on. Home Assistant accepts an ordinary
  `http` or `https` address of a host, at most 255 characters and with no
  credentials in it, and silently ignores anything else: the value becomes a
  link offered on the strength of one HTTP request.

### The answer to a report

`200` for an accepted report:

```json
{"status":"ok","config_entity":"sensor.living_room_panel_config"}
```

`400` for an unusable body; `403` when the token belongs to another account;
`404` when no loaded panel has that ID. Those three carry `status` alone.

`config_entity` is the entity ID the panel's config sensor has **now**. Home
Assistant looks it up in the entity registry by the sensor's unique ID for
every answer. The key is optional, and it is omitted when the sensor is not
registered.

It exists because an entity ID is not permanent and a client is otherwise told
it once, at pairing. Home Assistant itself offers to change the entity IDs of a
device when somebody names it or puts it in an area, which is the first thing
that happens to a new panel. The old ID then answers `404` for good, and the
config sensor is what every other entity ID is read out of, so a client left on
the old one can learn nothing more. The status report is the one exchange that
goes on working, because it names the panel and not an entity.

Rules for a client:

- a client that stored a **different** ID replaces the stored one and reads its
  config sensor again;
- an absent or empty key changes nothing;
- an ID set by hand in the client's own configuration file wins, and the key is
  then ignored.

## Panel push endpoint

Two routes a client **may** serve, on the port its discovery record advertises.
They exist because polling costs a client more than the payload is worth.

A client reads the player and its own config sensor to draw anything at all,
and the only way to read them over the REST API is to ask, on a clock, whether
they moved. For a client with a thread to spare that is a background cost. For
one whose HTTP client is synchronous it is not: the request stops everything
else the client is doing, twice a second, for a player that is usually paused
and a configuration that usually has not changed. On the ESP32-S3 panel that
shows up on the glass — its display is refreshed by the processor itself, and a
stalled main loop is a picture that jumps.

So Home Assistant delivers the two payloads instead, and the client's polls
stay behind them as the thing that notices delivery stopped.

`POST /api/push/player` — the state of the player this client draws.
`POST /api/push/config` — the state of this client's own config sensor.

Both carry the same document, and it is deliberately the same shape
`GET /api/states/<entity>` answers with, so that a client hands a push to the
parser it already has:

```json
{
  "state": "playing",
  "attributes": {"media_title": "...", "media_position": 41.0}
}
```

Both are authenticated with the `X-Panel-Push-Key` header, carrying the key the
client reported. `202` for accepted, `400` for an empty body, `403` for a
missing or wrong key, `413` for a body over the client's ceiling, `503` when
the client is not ready to apply one.

Requirements on a client that serves these:

- **report a `push_key`, or serve neither route.** The key is what Home
  Assistant tests for the capability, so a client that serves the routes and
  reports no key is a client nothing will ever be sent to;
- **mint the key locally.** It is not the access token and must not be derived
  from it: that token stays on the client and is readable through no route;
- **refuse every push while unpaired**, and mint a new key when paired again;
- **compare the key in constant time**, and bound the body;
- **go on polling.** A push is an optimisation and never an obligation on Home
  Assistant, which sends nothing while it is restarting, reloading the
  integration, or unable to reach the client. A client must fall back to
  asking when pushes stop, and the fallback must be slow enough to be worth
  having and quick enough to be noticed — the ESP32-S3 panel treats a push as
  fresh for thirty seconds and polls at that rate while they arrive;
- **apply a push through the same code as a poll.** Two parsers for one
  document drift, and the drift shows as a setting honoured one way and
  ignored the other.

What Home Assistant guarantees:

- it pushes only to a client that reported a key, and it sends that key;
- it pushes on change, not on a clock, and it coalesces a burst of changes to
  one delivery. Playback starting or stopping moves both payloads, because the
  config sensor carries `player_playing`;
- it does not retry. A delivery that fails is left to the client's fallback,
  because a queue of retries aimed at a client that is rebooting arrives as
  exactly the burst these routes exist to avoid.

## Card artwork

```text
GET  /api/media_controller/icons
GET  /api/media_controller/icon/<icon_id>/<variant>
```

The pictures a room card can draw. They used to be compiled into each client —
six in the ESP32 firmware, eight in the tablet — and a card stored a **1-based
index into that array**, so the set could grow only by reflashing every device
in the house, and reordering it would have silently moved everybody's icons.
The catalog is the integration's now, a card stores a stable identifier, and a
client downloads the picture it needs.

- an **icon identifier** is lowercase letters, digits and hyphens, at most 32
  characters, and it does not begin with a hyphen. It is stable for the life
  of the catalog and it is what a registry element stores. The first eight are
  `light-1`, `light-2`, `desk-lamp`, `desk-led-strip`, `fan`, `ac`, `blind`
  and `weather` — the names the two clients already carried compiled in, so
  every icon anybody has already chosen maps to itself and nothing migrates;
- the **catalog** is a document and carries no image data at all. That is what
  makes it safe to fetch on a schedule: it changes when the integration is
  upgraded and never otherwise, and a `revision` says when it did, so a client
  that has read it once need never read it again;
- it is deliberately **not a block on the config sensor**, for exactly the
  reason the layout backup is not one: that sensor is polled every
  `poll_interval_ms` — once a second by default — and a catalog on it would
  travel to every panel in the house every second for a list that changes when
  somebody updates HACS;
- a **variant** is a supported pixel size or the literal `png`. Anything else
  is a 404. An open size parameter would be an invitation to ask for 4096 and
  find out what the device does with it;
- both routes are **authenticated the ordinary way**, with the token the panel
  was handed when it paired. The token never reaches a browser: the editor
  pages use the separate public PNG preview route described below.

Both the T560 and paired ESP32 editors load PNG previews directly from
`GET /api/media_controller/icon-preview/<icon_id>` on its configured Home
Assistant origin. This additional route requires no authentication and serves
only catalog-listed PNG files shipped with the integration; it exposes no
installation data. The catalog and existing variant routes remain authenticated.
The browser must be able to reach that origin (including HTTPS compatibility).
Each device downloads artwork only for cards in its layout, never for editor
previews. Editor state includes `icon_preview_base`, the public URL prefix.

The catalog:

```json
{
  "revision": 2098342174,
  "sizes": [40],
  "esp32_bytes": 6408,
  "icons": [
    {"id": "desk-lamp", "label": "Desk lamp"},
    {"id": "blind", "label": "Blind"}
  ]
}
```

`label` is what an editor calls the icon. Nothing stores it and nothing
compares it, so it may be changed freely; `id` may not.

The two variants:

- **`png`** is the source artwork, for a client that can decode one. The T560
  panel fetches these for its layout cards;
- **a pixel size** is the picture pre-rendered to exactly that size, in
  exactly the bytes LVGL blits: an eight-byte header — the ASCII `MCI1` and
  the size twice, as two little-endian 16-bit values — followed by ARGB8888
  in the little-endian B, G, R, A order LVGL reads. The only published size is
  **40**, which is what a card on the paired ESP32 draws, and `esp32_bytes`
  says what one weighs so a client can size its buffer and refuse a truncated
  download without parsing anything.

  It is pre-rendered rather than served as a PNG because of a hardware fact,
  not a preference: the ESP32 firmware sets `LV_COLOR_16_SWAP` and leaves
  `LV_DRAW_SW_SUPPORT_SWAPPED` off, so LVGL's software renderer cannot
  transform a source at all — see AGENTS.md — and that device has no PNG
  decoder to spare either.

What a client must do with all of it:

- **share one decoded picture between every card that names it.** The cache is
  keyed on the identifier, so a page of sixty-four cards naming three pictures
  holds three of them and not sixty-four;
- **keep the cache bounded**, and prefer external RAM where there is any;
- **never persist the catalog.** It is small, it is cheap to fetch, and a copy
  in flash is a copy that goes stale;
- **fall back rather than fail.** An identifier the catalog does not publish,
  a download that does not arrive, a Home Assistant that cannot be reached and
  a picture of the wrong shape all mean the same thing to a card: draw the
  artwork the client carries itself. A missing icon never stops a card, a room
  page, or navigation.

Answers: `200` with the document or the bytes; `404` for an identifier the
catalog does not publish, a variant this build does not serve, and a file the
installation does not carry. A request whose identifier is not of the shape
above is a `404` before anything is opened: the identifier is resolved to a
catalog row and the filename is built from the row, so a path cannot be
expressed in one however it is spelled or escaped.

## Card appearance endpoint

```text
POST /api/media_controller/panel_card/<panel_id>
```

```json
{"rid": "a3f1c92d", "name": "Настільна лампа", "icon": "desk-lamp"}
```

A panel that hosts its own layout editor uses this to store the two things a
person can say about how a card is drawn. It is the narrowest endpoint here
and it is written that way on purpose: the editor a panel serves has no
authentication of its own — see `docs/ESP32_PAIRED_CONTROLLER.md` — and the
whole of that decision rests on there being nothing worth reaching through it.

- it changes **one element of one panel's registry, and nothing else**. The
  `rid` must already be in *that* panel's registry. There is no path here that
  creates an element, deletes one, points one at a different entity, names an
  entity at all, calls a service, or touches any other config entry;
- **a key that is absent means "leave this alone"** and a key that is present
  means "set it to this, including to nothing". The difference matters: a card
  whose name field simply shows the Home Assistant entity's own name must not
  have that name stored as a custom one because somebody changed its icon, or
  it would stop following the entity through a rename;
- `name` follows the rules in **Display names** above;
- `icon` is an identifier the catalog publishes, or `""` for automatic. There
  is no third option: no URL, no path and no upload;
- authentication and isolation are the status endpoint's, unchanged. The
  request carries the panel's own access token and Home Assistant accepts it
  only from the Home Assistant user created for **that** panel. One panel
  cannot rename another's cards;
- nothing is stored on the device. Home Assistant owns the registry, and the
  new name and icon arrive back the ordinary way, in the next config poll —
  which is also what makes a house with two panels agree about what a lamp is
  called without either of them telling the other.

Answers: `200` with `{"status": "ok", "rid": ..., "name": ..., "icon": ...}`,
echoing what was actually stored, so that a caller can see an empty name come
back as the entity's own; `400` for a body that is not usable, a name that is
too long or carries control characters, and an icon the catalog does not
publish; `403` when the token belongs to another account; `404` when no loaded
panel has that ID, and when that panel's registry has no such `rid`.

## Panel layout endpoint

```text
GET  /api/media_controller/panel_layout/<panel_id>
PUT  /api/media_controller/panel_layout/<panel_id>
```

A panel that lets a person arrange its registry into a grid keeps that
arrangement on the device, where it is edited. This endpoint is the durable
copy of it, and the only thing here that Home Assistant could not lose without
losing something a client cannot rebuild: wiping the tablet, reinstalling the
application, or replacing the hardware loses the file, and a panel derives the
same `panel_id` from the same machine, so it finds its layout again.

- the body is an **opaque blob**. Home Assistant stores the bytes it is handed
  and returns them unchanged; it never parses them, and no key inside them
  means anything to it. The grid format belongs to the client that draws it,
  which may change it without a change to this document;
- it is **its own endpoint and not a block on the config sensor**, deliberately.
  The config sensor is polled every `poll_interval_ms` — once a second by
  default — and a hundred-card grid is several kilobytes: it would travel to
  the device every second for data read twice in the life of a panel. Keeping
  it out also keeps it out of `revision`, so saving a layout cannot make the
  panel rebuild the page it has just saved;
- authentication and isolation are the status endpoint's, unchanged. The
  request carries the panel's own access token, and Home Assistant accepts it
  only from the Home Assistant user created for **that** panel. One panel can
  neither read nor overwrite another's layout;
- a body larger than **16 KiB** is refused. Home Assistant stores whatever it
  is given, so the ceiling is what stops a client growing its storage without
  limit;
- the layout **outlives the config entry**. Removing a panel from Home
  Assistant does not delete it, because surviving a reinstall is the entire
  purpose.

`PUT` answers `200` with `{"status": "ok"}`; `403` when the token belongs to
another account; `404` when no loaded panel has that ID; `413` when the body
is over the ceiling.

`GET` answers `200` with the stored bytes as `text/plain`; `404` with
`{"status": "no_layout"}` when that panel has never saved one, and the same
`403` and `404` as above.

A client uses it twice: once after every local save, so the copy is current,
and once when a person asks for the layout to be restored. Nothing polls it.

### What the ESP32 panels store

Home Assistant reads none of this. It is written down because two boards now
share the format, and a panel must not take the other one's copy for its own.

The square 480 x 480 panel has one arrangement:

```json
{"v": 1, "cols": 8, "rows": 8,
 "cards": [{"x": 0, "y": 0, "w": 2, "h": 2, "rid": "a3f1c92d"}]}
```

Geometry is in cells and `rid` names the registry element. `icon` may follow
it in a layout written before icons moved to the registry.

A panel whose display is not square, today the ESP32-S3 panel 4.3", has one
for each way it can hang. The top level is the landscape one, in the same
shape, and `portrait` holds the other:

```json
{"v": 1, "cols": 10, "rows": 6, "cards": [],
 "portrait": {"cols": 6, "rows": 10, "cards": []}}
```

- both are always written, whichever of them was edited, so a copy is never
  half of what the panel shows;
- a card's name and icon are not in it. They belong to the registry element
  and are the same in both arrangements;
- a panel restores a copy only when every grid in it is its own, and otherwise
  says why and keeps what it has. The copy is kept per `panel_id`, which is
  the hardware address, so a foreign one means that this panel once ran
  another board's firmware. A document that names no grid at all is taken to
  be from the panel reading it;
- after a restore the 4.3-inch panel leaves out cards whose element is no
  longer in the registry.

This did not raise `contract_version`. No payload, endpoint or status code
changed, Home Assistant stores the second form exactly as it stored the first,
and a 480 x 480 panel still writes the bytes it always did.

## Panel firmware endpoint

```text
GET /api/media_controller/panel_firmware/<panel_id>
GET /api/media_controller/panel_firmware/<panel_id>/<nonce>
```

Added in version 8, and it exists because a panel on a wall could otherwise
only be updated by taking it off the wall. Which in practice meant it was
never updated, and no firmware fix — including a security one — could reach an
installed device.

**Home Assistant fetches the image; the client does not.** A panel on an
isolated VLAN has no route to the internet, and putting a certificate bundle
and TLS on a device so it could reach a public host costs flash and adds an
attack surface for nothing. Home Assistant downloads the released image,
verifies its published SHA-256, and serves the bytes it verified over the
local network. Nothing is downloaded because a device asked: the image is
fetched when a person presses Install, and only then is the client told a
version is waiting.

**Two routes, because the download cannot carry a token.** ESPHome's HTTP
update client sends no `Authorization` header at all — its flash action takes
a URL, an MD5 and HTTP Basic credentials, and nothing else. So:

- the **manifest** is authenticated exactly like the status and layout
  endpoints: the client's own token, and only the Home Assistant user created
  for that panel. It answers only about that panel's own pending build;
- the **image** route is unauthenticated by necessity, and guarded by the
  single-use nonce the manifest handed out. The nonce is not the token and
  grants nothing else: it names one panel and one build — a board and a
  version — it is spent the first time it is presented, and it expires five
  minutes after it is issued.
  A client that has to retry asks for the manifest again, which it can,
  because that call carries its token.

The manifest answers `200` with:

| Field | Meaning |
| --- | --- |
| `status` | `ok`, or `up_to_date` when nothing is waiting |
| `version` | The build being offered |
| `board` | The board it was built for |
| `contract_version` | The revision of this document it speaks |
| `size` | The image in bytes |
| `md5` | Of the bytes Home Assistant holds, for the client's own check |
| `sha256` | What Home Assistant verified the download against |
| `path` | Where to fetch it, **as a path and not a URL** |

`path` is a path on purpose. The client already knows where Home Assistant is
— it just asked it something — and Home Assistant guessing at its own external
address is how a device ends up fetching from somewhere it cannot reach. A
client joins it to the address it already uses, and refuses a path that is not
on this route.

`board` was added after version 9 shipped, with the second board. **A version
does not name an image**: both boards are released together and carry the same
number, so an image is a board *and* a version everywhere it is chosen, held or
served. Home Assistant takes the board from the panel's profile and never from
a request, and the `update` command still carries a version alone, because the
command is already addressed to one panel. An integration from before the field
sends none. It knows the 480 x 480 board and no other, so an absent `board`
means `esp32-s3-4848s040`.

It answers `403` when the token belongs to another account, `404` when no
loaded panel has that ID, `409` with `wrong_board` when the panel reports a
board that does not agree with its profile, and `503` with `not_ready` when the
image is no longer held — which is what an unrelated Home Assistant restart looks like
from the device.

The image route answers `200` with `application/octet-stream`, and `404` for a
nonce that is spent, expired, or belongs to another panel. A panel whose entry
has been unloaded — removed, or its token revoked — is refused here too, and so
is one whose reported board does not agree with its profile.

Two things this cannot become:

- **it is not a proxy.** No request names what is fetched. The route serves
  one image, chosen when the nonce was issued, from what Home Assistant has
  already downloaded and verified;
- **it is not a way in.** Nothing in the published firmware authorises an
  update on its own. The authority is the per-device token minted at pairing
  and revoked when the panel is removed, so an attacker holding the public
  binary cannot flash a panel with it.

### The board a panel reports

A panel's profile is settled once, when it is added: from its discovery record,
from what a person chose on the pairing form, or from the fallback of an
integration that did not know it. Its `board` is what the firmware knows about
itself. Home Assistant offers, prepares and serves a firmware only while the two agree:

| Board of the profile | The panel reports | Firmware |
| --- | --- | --- |
| `esp32-s3-4848s040` | the same, or nothing | its own builds |
| `esp32-s3-4848s040` | another board | none |
| any other board | the same | its own builds |
| any other board | nothing, or another board | none |

**Reporting nothing is agreement for the 480 x 480 board only.** Every firmware
from before the field runs on that board and says nothing, so those panels are
updated exactly as they were. No firmware for another board was ever published
without the field, so a panel that was added as one and says nothing is really
an older 480 x 480 panel.

The rule is asked at every step rather than once: by the update entity when it
decides what to offer, when Install is pressed, by the manifest, and by the
image route. A panel that does not agree also gets a repair issue; see **The
integration's side** under **Version compatibility**.

### What a client has to do to be updatable

A client that cannot install a firmware simply ignores the `update` command,
and this endpoint is never called. A client that can must:

- **verify the image before it is booted.** The digest Home Assistant serves
  is of the bytes it holds, so a transfer that went wrong is caught on the
  device rather than discovered on the wall;
- **refuse a manifest that names another board**, before fetching anything. The
  digest cannot catch this one: an image for the other board arrives intact,
  boots, joins the Wi-Fi, reaches Home Assistant and is confirmed by the next
  rule — with a black screen, because it drives a display that is not there,
  and only a USB cable undoes it. A manifest with no `board` is for
  `esp32-s3-4848s040`, because an integration that sends none knows no other:
  that panel accepts it, and a client on any other board refuses it;
- **say which board it runs on**, as `board` in every status report. A client
  on any board but the 480 x 480 one is offered nothing until it has;
- **keep the previous image until the new one has proved itself**, and prove
  it by more than starting. A build that boots and can never reach Home
  Assistant again is exactly the failure this mechanism exists to undo, and
  nothing resets on its own to reveal it. The ESP32 panel confirms an image
  only after it has re-read its config sensor and had a status report
  accepted, and restarts deliberately if it has not managed both within ten
  minutes — the restart is what hands the decision to its bootloader;
- **leave everything that is not the application alone.** Wi-Fi credentials,
  the Home Assistant address, the token, the config entity and the room
  layout all survive an update, because an application update writes the
  application and nothing else;
- **refuse the command if any of that came from its own compile.** The
  previous rule holds only for a client that keeps those five things outside
  the application. What Home Assistant serves is a published, impersonal
  build, so a client that was given its Wi-Fi, its address or its credentials
  while it was being compiled does not keep them across this update — it
  loses them, and the first one is the one that takes it off the network for
  good. Such a client is built by whoever configured it and is updated the
  same way; the `update` command is not for it, and it ignores the command
  rather than acting on it. The ESP32 panel decides this from whether an
  address was compiled into it: the factory image has none and learns
  everything at runtime, so another copy of the factory image can replace it;
  a build from the ESPHome package has one, and refuses.

**A client from before version 8 cannot be updated this way and must not be
offered it.** There is nothing in such a build to tell: it has no update
client at all. Home Assistant asks the reported contract version and offers
nothing below 8, and the repair issue below is what sends its owner to the
USB installer instead. This is the one case no code on either side can work
around, and it is why the reported contract version rather than the release
version decides.

### The release index

What Home Assistant reads to learn that a build exists: one file, `versions.json`,
published beside the web installer and written by `tools/make-web-installer.py`.
No client reads it. It is described here because integrations already
installed do, and its shape is therefore as frozen as a payload's.

```json
{
  "latest": "0.7.0",
  "builds": [
    {
      "version": "0.7.0",
      "contract_version": 9,
      "manifest": "firmware/0.7.0/manifest.json",
      "ota": {
        "path": "firmware/0.7.0/media-controller-paired.ota.bin",
        "size": 2012345,
        "sha256": "…",
        "md5": "…"
      }
    }
  ],
  "boards": {
    "waveshare-s3-touch-lcd-4.3": {"latest": "0.7.0", "builds": ["…"]}
  }
}
```

- **the top level is the 480 x 480 board, `esp32-s3-4848s040`, and nothing
  else.** Every integration released before `boards` existed reads `builds` and
  offers what it finds to every ESP32 panel it has, so a build for any other
  board must never appear there;
- `boards` holds every other board, by its slug, each in the shape the top
  level has. An older integration ignores the key;
- a board is offered its own builds or none. One that is missing from the index,
  or whose section cannot be read, has no update — it does not fall back to the
  top level;
- the file comes from a public page and is read as untrusted input. An entry
  that cannot be read is dropped, and an unreadable section for one board
  changes nothing for another.

## Version compatibility

The number above is not decoration: both halves of the contract carry it in
code and compare it, because a panel and the integration are released
separately and either can be the older one.

- the integration publishes its own as `contract_version` in the config
  sensor, to every client;
- a panel reports its own as `contract_version` in its status report.

The number to compare is this document's version, never a release number.
`integration-v1.2.0` and `panel-v0.5.0` say when a build shipped, not what it
understands: two builds a month apart may implement the same protocol, and two
builds an hour apart may not.

**An absent value means older.** Every build on either side from before this
rule existed sends nothing, so a missing `contract_version` is read as 0 and
compared like any smaller number. It is never an error, and neither side may
refuse a payload or a report over it.

### The integration's side

Home Assistant raises a repair issue naming the panel when that panel's
contract version is lower than its own, and clears it once the panel reports
the current one.

Since version 8 it also steps aside for a client that has a firmware update
entity holding out a build it can install. Two mechanisms saying the same
thing in different words would be worse than either, and the entity says it
better: it names the version and it has a button. It steps aside only while a
build is actually on offer — a panel that is behind with nothing published for
it, or with a build held back because the integration is the older half, is
still reported here, because otherwise nothing would report it. A panel that
has **never reported at all** is never suppressed: it has no version to
compare, so the entity has nothing to say about it.

**Every panel is checked the same way**, because every panel behaves the same
way: the tablet and the paired ESP32 firmware both pair, both poll the config
sensor and both report. Only the remedy differs, so the client profile picks
the wording of the issue and nothing else — a tablet is rebuilt and copied to
the device, and an ESP32 is installed again over USB from the web installer.
The ESP32-S3 panel may instead have been built from the ESPHome package, and
its wording says what to do then; the ESP32-S3 panel 4.3" has no such build,
and its wording does not mention one.

A panel that has **never reported at all** is the case that matters in
practice, because it is otherwise invisible: its battery, screen, page and
settings entities simply sit unavailable forever with nothing to explain them.
Silence alone cannot prove a stale build — a device is also silent when it is
switched off — so what is asked is whether the panel has *ever* reported in
the life of the installation, which the integration already records outside
its own memory as the device's software version. A device that is merely off
carries one; a device that cannot report never has. A grace period after the
entry loads covers a panel that was paired moments ago or is still booting,
and the issue clears itself the moment the panel reports.

**A panel that was added as the wrong device type** gets a repair issue of its
own, by the rule under **The board a panel reports**. It names the board the
panel reports, the type it was added as, and the type to add it again as, since
a profile cannot be changed on a panel that is already stored. Three cases lead
to it:

- the panel reports a board that is not the one of its profile. A tablet's
  profile has no board, so for a panel stored as a tablet that is any board at
  all: an ESP32 panel an older integration did not know;
- the panel was added as a board other than the 480 x 480 one, has reported a
  `version`, and reports no board;
- the panel reports a board this integration has no profile for. The remedy
  then starts with upgrading the integration.

While it stands, the issue about the contract version is not raised for that
panel. The remedy of that one is an install, and which image to install is
exactly what is in doubt. It is judged from reports of the current run only, and
clears when the panel reports a board that agrees or is removed.

### A client's side

A client that finds the integration older than itself reports it where its own
user looks, and treats it as a configuration warning rather than a lost
connection: Home Assistant answered, it simply speaks an older protocol. The
T560 panel puts it on its status line; the paired ESP32 firmware writes it to
its ESPHome log, once per version seen, because it has no line to spare on
screen and a warning every poll cycle would bury everything else.

### Clients that do not participate

There are none left. Every maintained client is a panel: it pairs, it polls,
it reports, and it names the contract version it speaks. Up to version 8 the
classic ESP32 firmware was the exception — it never reported, so there was no
version of its own to compare — and version 9 removed it.

### What version 9 removes, and why that is allowed

Every version through 8 was additive on the wire: an older client ignored what
it did not understand and kept working. Version 9 breaks that once, by
deleting `slots` and `slot_count` from the config sensor.

That is admissible for exactly one reason, and it is not a general licence:
**the only client that ever read either key is deleted in the same change.**
The classic ESP32 firmware was built on `platform: homeassistant` sensors and
`homeassistant.service` calls, so it required the ESPHome integration by
construction and could not be carried into this version at all. Removing a
block that no client reads is bookkeeping; removing one that a released client
reads would not be, and this document has never done it and should not.

The two additions of version 9 are additive in the ordinary sense, and the
compatibility matrix is the usual one:

| Integration | Client | What happens |
| --- | --- | --- |
| 9 | 9 | Everything below works. |
| 9 | 8 | The client ignores `theme` and never sends `diagnostics`. Its player keeps the colours it has in flash, and the sensors that read them stay unavailable. Home Assistant raises the repair issue for a client that is behind. |
| 8 | 9 | The client is sent no `theme` and keeps the colours it stored; the integration ignores `diagnostics` it does not know. The client reports that Home Assistant is behind. |

A T560 panel is unaffected in either direction. It never read `slots`, it has
no theme block — its skins carry their own palettes — and it reports no
diagnostics, so a tablet that speaks version 8 and one that speaks version 9
send and receive exactly the same bytes.

## Services

`media_controller.refresh`

| Field | Required | Meaning |
| --- | --- | --- |
| `entry_id` | no | One controller entry; omit for all loaded entries |

`media_controller.play_queue_item`

| Field | Required | Meaning |
| --- | --- | --- |
| `entity_id` | yes | The Music Assistant `media_player` |
| `queue_item_id` | yes | A value from `queue_ids` in the queue payload |

Playback of a queue entry must go through this service. Calling
`media_player.play_media` with a queue item replaces the queue and is a bug.

Playlist playback goes through `music_assistant.play_media` with a `uri` from
the playlists payload.

## Refresh timing

- Playlists refresh at setup and every six hours.
- The queue refreshes after a Music Assistant title change, behind a cancellable
  three-second debounce.
- Overlapping queue calls are prevented; obsolete delays are cancelled.
- Room states ride the config sensor poll, which panels read about once a
  second; see **Room states** below.
- Clients poll Home Assistant for entity state. They must request single
  entities (`/api/states/<entity_id>`), never the full `/api/states` list.
- A client polls only for what the page on its screen draws; see **Request only
  what the active page draws** below.

### Request only what the active page draws

Every client shows one page at a time, and asks Home Assistant only for what
that page displays. A payload is polled while the page that draws it is the
page on screen, and not otherwise. This is a rule about repeating polls, and
it is not optional: a room page of a hundred cards cost eight requests a second
behind a player page nobody had left, and every panel in the house was reading
a playlist sensor no one was looking at.

The rule has two halves, and a client that implements one without the other is
not conformant:

- the poll cycle asks for a payload only while its page is showing;
- the page fetches that payload once, at the moment it opens, so it never opens
  on data that stopped being read when the person navigated away.

Where each half lives in this repository:

```text
clients/t560/src/application.c          poll_states, gated with page_is;
                                        enter_page, the fetch on opening a page
firmware/media-controller-ui.yaml       every page's on_load calls one of
                                        refresh_player, refresh_queue,
                                        refresh_playlists, refresh_room
firmware/media-controller-paired.yaml   the poll cycle, gated on current_page,
                                        and the four scripts it names
```

Three things are deliberately outside the rule, and a fourth needs a reason
written next to it:

- **the config sensor.** It has no page of its own and is read every cycle
  whatever is showing, because it carries the room states and is the channel
  `commands` arrives through. A command that took a minute to arrive would read
  as broken. It is also why `player_playing` is in it: the screen timeout runs
  on every page, and polling the player behind the others for that one fact is
  what this section forbids.
- **the panel status report.** It is a push, not a request for something to
  draw.
- **one-shot cache fills** — the icon catalog and the card pictures. Each stops
  of its own accord once what it wanted has arrived, and both clients serve a
  layout editor that lists the catalog whatever page their screen is on.

When adding a request, name the page that needs it, gate it on that page, and
give that page a way to fetch it the moment it opens. When adding a page,
decide what it draws before deciding what it looks like. A request no page
needs does not belong in a client.

### Room states

The current state of every registry element, rendered by the integration
into the config sensor beside the registry:

```json
{
  "room_states": {
    "a3f1c92d": ["on"],
    "7c41b8e0": ["heat", 21.5, 22.0],
    "9d2e7a41": ["sunny", 15.5, 62],
    "b71f0c2e": ["21.5", "°C"],
    "3f9a01cd": ["opening", 40],
    "1a2b3c4d": ["on", 60]
  }
}
```

One small array per element, keyed by `rid`:

- a light and a switch travel as the bare state — `on`, `off`, `unavailable`
  — because for them the state is the whole of the content;
- a cover travels as the state and `current_position`, the percentage open
  it reports. The state alone says `open` or `closed` and cannot say how far;
  a client that draws a position control has to be told the number it is
  moving, and cannot ask for the attribute itself for the same reason the
  block exists at all. A cover that reports no position sends JSON null in
  its place, which is the case for every blind that only opens and closes;
- a fan travels the same way: the state and `percentage`, the speed it
  reports. The state alone says `on` or `off`; a fan running at a single
  speed, or one that is off, reports no `percentage` and sends JSON null;
- a thermostat travels as the mode, the room temperature and the setpoint;
- a weather block as the condition, the temperature and the humidity;
- a sensor block as the value and the unit;
- a reading the entity does not report travels as JSON null, which a client
  reads as "no reading" rather than as zero;
- an element whose entity is gone reads as `unknown` rather than keeping a
  stale value.

The block exists because a panel cannot render these itself. Its first shape
was a template the device POSTed to `/api/template`, one request for every
card on the page — but that endpoint answers administrators only, and a
panel's token belongs to a dedicated non-administrator user, so Home
Assistant refused it with 401 and every card stayed blank. The tablet never
noticed: it asks for one entity at a time through `/api/states/<entity_id>`,
which any caller with read access may use. The integration renders here what
the ESP32 panel can no longer ask for, and the ESP32 panel reads it out of
the same poll that carries the registry, at no extra request of its own.

Rules a client must follow:

- `room_states` is outside `revision`, exactly like `settings` and
  `commands`: states move constantly while the house is simply being used,
  and a re-layout on every toggle would rebuild the room page out from
  under the finger that caused it;
- it is sent **only to panels**, and only beside an `entities` block. A
  source is sent neither;
- a client that has no use for the block ignores it. The T560 panel reads
  per-entity state and ignores the whole of it; an older ESP32 panel reads
  nothing and behaves exactly as it did before the block existed, which is
  why this addition moves no version number;
- **an array may grow, and a client reads only the positions it knows.** The
  cover's `current_position` was added after the block shipped, and a panel
  built before it reads the state out of position 0 and never looks at
  position 1. The fan's `percentage` is a second element added the same way,
  in a group added the same way. That is what makes a reading addable to a
  domain without moving the contract version: a value a client does not read
  costs it nothing, and one it expects is either there or JSON null.

## Direct Music Assistant state

Media metadata, position, duration, volume, shuffle, and repeat are read from
the Music Assistant `media_player` entity directly, not from this integration.
The one thing repeated here is whether it is playing, as `player_playing` in a
panel's config sensor, for the reason given there. Transport actions are
ordinary `media_player.*` service calls. The integration exists only for what
Music Assistant does not expose in a form a small client can consume.

## Changing the contract

1. Update this file first, including the contract version at the top of it.
2. Raise the same number in the two places that hold it in code:
   `CONTRACT_VERSION` in `custom_components/media_controller/contract.py` and
   `T560_PANEL_CONTRACT_VERSION` in `clients/t560/src/app_config.h`. A
   constant that has drifted from this document is worse than no constant,
   because both sides compare against it.
3. Bump `version` in `custom_components/media_controller/manifest.json`.
4. Update every consumer in the same pull request: `firmware/`, `clients/`.
5. If a released client cannot read the new shape, raise the contract version
   above and keep the old shape until every client is updated.

Tests that protect the contract:

- `tests/test_transformations.py` — payload construction, including which
  blocks each kind of entry is sent and which it is never sent;
- `tests/test_registry.py` — `rid` generation and stability, the per-profile
  limits, an empty registry and one at its limit;
- `tests/test_profiles.py` — which controls a client is told to draw,
  including the climate rules and the card domains;
- `tests/test_migration.py` — the stored halves of the entry migrations,
  including that version 4 leaves nothing of the room-control slots behind;
- `tests/test_panel_state.py` — the status report is validated rather than
  trusted, the diagnostics block included;
- `tests/test_theme.py` — the `theme` block: what a colour and an opacity
  are, and what a client is sent when it has no theme;
- `clients/t560/tests/test_panel_config.c` — payload parsing on the client
  side, including an unknown control name, a climate element and its bounds,
  the registry limit, and the skin select;
- `clients/t560/tests/test_panel_grid.c` — the client-side layout the backup
  endpoint carries: what is a usable grid and what is dropped;
- `tests/test_layout_backup.py` — the layout a panel stores here: that it is
  opaque, private to one panel, and bounded;
- `tests/test_room_grid.py` — the ESP32 side of the same copy, by compiling the
  grid component and running it: that the 480 x 480 panel's stored blob, answers
  and backup have not moved by a byte, that a 4.3-inch panel keeps its two
  arrangements apart, and that neither restores the other's;
- `tests/test_icon_catalog.py` — the icon identifiers and the variants: that
  an identifier is a key and never a path, that a reordered catalog moves
  nothing, and that the pre-rendered variant is exactly the shape it claims;
- `tests/test_card_appearance.py` — display names: trimming, the bound,
  Unicode, clearing, refusal of control characters, and setting the name and
  the icon of one element by `rid` without touching another;
- `tests/test_pairing.py` — the rules that guard the provisioning endpoint
  Home Assistant serves for a client that polls;
- `tests/test_bootstrap.py` — the rules behind the other direction: what a
  panel's answer means, what an address, a token and an entity ID have to look
  like before they are sent, and what has to be true before a token leaves
  Home Assistant at all;
- `tests/test_factory_firmware.py` — that the shipped image stays universal:
  no address, no credentials, no duplicated interface, and a discovery record
  that names the port it serves;
- `tests/test_panel_state.py` — the settings, the command channel, and the
  validation of a status report;
- `tests/test_contract.py` — the rule that decides a panel is running a build
  older than the contract, including the never-reported case;
- `tests/test_firmware_release.py` — which published build a panel is offered:
  the release index read as untrusted input, `boards` included, the contract
  and version rules that hold a build back, and what a download nonce permits;
- `tests/test_panel_firmware.py` — that two boards on one version number never
  receive each other's release, image or nonce, what the manifest answers, that
  a panel whose reported board does not agree with its profile is refused at
  every step and named in a repair issue, and which entities a client without a
  dimmable backlight is not given;
- `tests/test_screen_off_while_playing.py` — the switch and what it shows before
  anybody chooses, and that the config sensor is written when playback starts or
  stops and not when anything else about the player moves;
- `clients/t560/tests/test_power_button.py` — the tablet side of the settings,
  of the display request, and of the timeout during playback.
