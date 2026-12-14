# SymphonyVP for Home Assistant

A Home Assistant integration for the [SymphonyVP](https://github.com/alexscotti/symphonyvp)
video processor. It gives you:

- the box's settings as `select` and `number` entities, its readings as sensors and its
  actions as buttons;
- pages of your own Home Assistant entities in the box's on-screen menu, drawn over the
  film, worked with the box's remote;
- the box's remote keys as Home Assistant events, and services to show a message over the
  picture, open and close the menu, and press menu keys.

Everything goes through the box's public HTTP API (docs/api.md in the SymphonyVP
repository). Nothing leaves your network.

## Install

With [HACS](https://hacs.xyz):

1. HACS, the three-dot menu, **Custom repositories**.
2. Repository: `https://github.com/alexscotti/symphonyvp-homeassistant`, type
   **Integration**, **Add**.
3. Find **SymphonyVP** in HACS, **Download**, and restart Home Assistant.

By hand: copy `custom_components/symphonyvp` into your Home Assistant's
`config/custom_components/`, and restart.

## Set up

The box announces itself on the network (`_symphonyvp._tcp`), so Home Assistant usually
finds it: **Settings, Devices & services** shows "SymphonyVP found"; press **Add**.

If it is not found: **Add integration**, **SymphonyVP**, and enter the box's address
(`symphony-vp-0.local`, or its IP address) and port (80).

## Entities

All of them belong to one device, the box.

- **Settings.** Every setting the box lists in its schema becomes an entity: a choice
  setting a `select` (the options are the box's own labels), a number setting a `number`
  with the box's range, step and unit. Profile settings (Display Peak, Curve and the rest)
  are those of the active profile; **Profile** selects which profile is active. A setting
  the box shows only in some cases (Contrast only for some curves, for example) is
  unavailable while it does not apply. The list comes from the box, so a box update that
  adds a setting adds an entity: the integration reloads by itself when the box restarts
  with new software or a new list.
- **Sensors.** Input format (resolution, rate, colour format, bits; the HDR metadata as
  attributes), HDR (PQ, HLG or SDR), Dolby Vision (Off, On, Low latency), Frame peak and
  Source peak (nits, while the box is tone mapping), Look-ahead delay (ms; the frames held
  as an attribute), Picture delay (ms: the picture's whole delay, what an AVR's lip sync
  needs), AVR lip sync (ms: what to set the AVR to; see Lip sync for an AVR), Processing
  now (on, or bypass during a Compare), Output mode, Output signal (SDR, or the HDR
  one; colour format, bits, colorimetry and frame packing as attributes) and Aspect ratio
  (the film's ratio found from its black bars, e.g. 2.39; see A lens memory for each
  film).
  Settings and readings are read every 10 seconds.
- **Buttons.** Compare (bypass for 30 seconds, then back by itself), Toggle bypass
  (switches the Processing setting between On and Bypass), Undo (the last settings change)
  and Restart.

## Menu pages

A menu page is a list of Home Assistant entities that appears in the box's on-screen menu.
Each page is a door on the menu's first page, after the box's own rows, labelled with the
page's title.

To build one: **Settings, Devices & services, SymphonyVP, Configure**, **Add a page**. Give
it a title and choose its entities; the rows appear in the order of the list (drag to
reorder). Add as many pages as you like, then **Save**. **Change a page** and **Remove a
page** are in the same menu.

Each entity becomes a row:

| Entity | Row |
|--------|-----|
| `select`, `input_select` | a choice of its options |
| `switch`, `input_boolean` | a choice, On or Off |
| `number`, `input_number` | a number, with its range, step and unit |
| `button`, `input_button`, `script`, `scene` | an action: OK presses or runs it |
| `sensor`, `binary_sensor` | information, with its unit |

An entity that is unavailable shows as a grey row.

With the remote, Left and Right (or OK) change a choice or a number. The box shows the new
value at once, marked as waiting; Home Assistant makes the change (the same as you
choosing it in Home Assistant) and the row shows the result. When the change does not
work, the row goes back to the value it had and the page shows the reason in one line at
its top. A value that changes in Home Assistant while the page is up shows at once.

The page's words are your entities' names, as Home Assistant shows them. The page is
drawn in Home Assistant's language when the box has the fonts for it (Chinese and
Japanese included); otherwise in the box's Latin fonts.

### A Kodi setting on the menu

Any entity can go on a page, so a setting of another device can too, through a template
entity. [`examples/kodi_setting.yaml`](examples/kodi_setting.yaml) puts Kodi's "Sync
playback to display" setting on a page as a select. It uses the Kodi integration's
`kodi.call_method` action with Kodi's `Settings.GetSettingValue` and
`Settings.SetSettingValue` methods: Kodi answers a Get with a `kodi_call_method_result`
event, and a trigger-based template select takes its state from that event.

```yaml
template:
  - triggers:
      - trigger: event
        event_type: kodi_call_method_result
        event_data:
          entity_id: media_player.kodi
    select:
      - name: Kodi sync to display
        unique_id: kodi_usedisplayasclock
        options: "{{ ['On', 'Off'] }}"
        state: >
          {% set d = trigger.event.data %}
          {% if d.input.method == 'Settings.GetSettingValue'
                and d.input.params.setting == 'videoplayer.usedisplayasclock' %}
            {{ 'On' if d.result.value else 'Off' }}
          {% else %}
            {{ this.state }}
          {% endif %}
        select_option:
          - action: kodi.call_method
            target:
              entity_id: media_player.kodi
            data:
              method: Settings.SetSettingValue
              setting: videoplayer.usedisplayasclock
              value: "{{ option == 'On' }}"
          - action: kodi.call_method
            target:
              entity_id: media_player.kodi
            data:
              method: Settings.GetSettingValue
              setting: videoplayer.usedisplayasclock

automation:
  - alias: Read the Kodi setting for the SymphonyVP menu
    triggers:
      - trigger: homeassistant
        event: start
      - trigger: state
        entity_id: media_player.kodi
        from: "off"
      - trigger: time_pattern
        minutes: "/10"
    actions:
      - action: kodi.call_method
        target:
          entity_id: media_player.kodi
        data:
          method: Settings.GetSettingValue
          setting: videoplayer.usedisplayasclock
```

Put it in `configuration.yaml` (or a package), change `media_player.kodi` to your Kodi
entity, restart, and add **Kodi sync to display** to a menu page. The automation reads the
setting when Home Assistant starts, when Kodi comes on, and every 10 minutes, so a change
made in Kodi itself shows too. For another setting, change the setting's id (Kodi's
settings ids are in its `Settings.GetSettings` answer) and the options: a setting with a
list of values maps each value to a label, as `'On' if ... else 'Off'` does here.

## Events

| Event | When | Data |
|-------|------|------|
| `symphonyvp_key` | a key on the box's remote while the box's menu is closed | `key`, `source` (`ir` or `bluetooth`), `entry_id`, `host` |
| `symphonyvp_menu_action` | an action row of one of your pages is chosen | `entity_id`, `page`, `page_title`, `seq`, `entry_id`, `host` |
| `symphonyvp_delay` | the picture's delay changed (a new film, frame rate or format, the Look-ahead setting), or the box's Audio or Audio Offset setting: needs SymphonyVP 0.8.1 | `picture_ms`, `lookahead_ms`, `lookahead_frames`, `rate`, `audio` (`on` or `off`) and `audio_offset` (ms; both from SymphonyVP 0.8.2), `entry_id`, `host` |
| `symphonyvp_aspect` | the aspect ratio the box finds from the black bars changed (a new film, one that changes ratio, an input with none to find) and has held 2 seconds: needs SymphonyVP 0.9.0 | `state` (`detected`, `searching`, `cropped` or `unavailable`), `ratio` (e.g. `2.39`; null unless `detected`), `entry_id`, `host` |
| `symphonyvp_output` | the box's video output changed (a new film, frame rate or format, an output setting, another profile) and has held 2 seconds: needs SymphonyVP 0.8.2 | `mode` (e.g. `2160p23hz`), `colour_format`, `depth`, `signal` (`SDR`, or the HDR one), `colorimetry`, `frame_packing`, `output_mode` (the active profile's Target Colour Space), `input` (what the output is made from: `present`, `eotf`, `dolby_vision`, `lldv`, `max_cll`, `max_fall`, `mastering_peak`, `mastering_black`), `entry_id`, `host` |

The box's own keys (Menu, Play/Pause) keep their meaning on the box and are reported too.
For example, an automation that dims the lights on a remote key:

```yaml
automation:
  - alias: Lights down from the SymphonyVP remote
    triggers:
      - trigger: event
        event_type: symphonyvp_key
        event_data:
          key: down
    actions:
      - action: light.turn_off
        target:
          area_id: theater
```

## Lip sync for an AVR

When the sound does not go through the box (its Audio setting is Off), the AVR
has to hold the sound back by as long as the box holds the picture. That delay
changes with the film: the look-ahead depends on the frame rate, and an SDR
picture has none.

The **AVR lip sync** sensor is the figure to set the AVR to, in milliseconds:
the picture's delay plus the box's Audio Offset (no less than 0) while Audio is
Off, and 0 while Audio is On (the box then holds the sound back itself, and the
AVR must not add to it). The **Picture delay** sensor is the picture's delay
alone (the box's `audio.picture_ms`): use it instead when the box's Audio is On
but the AVR takes its sound from the player another way.

With SymphonyVP 0.8.1 or later the sensors change the moment the box's delay
does, and the `symphonyvp_delay` event fires; from 0.8.2 they follow the box's
Audio and Audio Offset settings at once too. With older versions they follow
within 10 seconds.

An automation that sets the AVR from it, for an AVR whose integration has an
audio delay entity (the entity name here is an example):

```yaml
automation:
  - alias: AVR lip sync follows the SymphonyVP
    triggers:
      - trigger: state
        entity_id: sensor.symphonyvp_avr_lip_sync
    conditions:
      - condition: template
        value_template: "{{ trigger.to_state.state not in ['unknown', 'unavailable'] }}"
    actions:
      - action: number.set_value
        target:
          entity_id: number.avr_audio_delay
        data:
          value: "{{ trigger.to_state.state | int }}"
```

If the AVR's delay has a smaller range than the picture's (some stop at
around 500 ms), keep the box's Look-ahead short enough to fit, or let the
sound go through the box.

## A display picture mode for each film

The `symphonyvp_output` event (SymphonyVP 0.8.2 or later) fires when the box's
output changes and has held 2 seconds, so a display can switch picture mode for
each film without polling: SDR or HDR10 by the `signal` the box sends, 3D by
`frame_packing`, or by the film's own HDR in `input` (its mastering peak, say),
whatever the box sends out. The **Output signal** sensor follows the same
change. An example, for a display whose integration has a picture mode `select`
(the entity and option names here are examples):

```yaml
automation:
  - alias: Display picture mode follows the SymphonyVP
    triggers:
      - trigger: event
        event_type: symphonyvp_output
    actions:
      - action: select.select_option
        target:
          entity_id: select.projector_picture_mode
        data:
          option: >-
            {%- set d = trigger.event.data -%}
            {%- set peak = (d.input or {}).get('mastering_peak') or 0 -%}
            {%- if d.frame_packing -%}3D
            {%- elif d.signal == 'SDR' -%}SDR
            {%- elif peak > 1000 -%}HDR 4000
            {%- else -%}HDR
            {%- endif -%}
```

## A lens memory for each film

From SymphonyVP 0.9.0 the box finds the film's aspect ratio from its black bars,
for any input (SDR or HDR, tone mapped or not). The **Aspect ratio** sensor is
that ratio, one of the standard film ratios from 1.33 to 2.76; it is unknown
while the box is still looking, and its `detection` attribute says why
(`searching`, `cropped`, `unavailable`). A ratio is taken once it has held 3
seconds, and subtitles in a bar or a dark scene do not move it. The box only
reports it: its own Screen setting still takes the ratio a controller sets.

An example that picks a projector's lens memory from it (the entity and option
names here are examples):

```yaml
automation:
  - alias: Lens memory follows the film
    triggers:
      - trigger: state
        entity_id: sensor.symphonyvp_aspect_ratio
    conditions:
      - condition: template
        value_template: "{{ trigger.to_state.state not in ['unknown', 'unavailable'] }}"
    actions:
      - action: select.select_option
        target:
          entity_id: select.projector_lens_memory
        data:
          option: "{{ 'Scope' if trigger.to_state.state | float > 2.0 else 'Flat' }}"
```

## Actions (services)

| Action | Fields | What |
|--------|--------|------|
| `symphonyvp.show_message` | `text`, `area` (default `homeassistant`), `seconds` | text over the picture, in one of the box's on-screen message areas. The integration defines the `homeassistant` area (top, centred, up to 3 lines, 5 s) when the box has none of that name; change it on the box's web page (Display, On-screen messages) and your changes are kept |
| `symphonyvp.open_menu` | `page` | open the menu on one of your pages (by title); without `page`, on the box's first page |
| `symphonyvp.close_menu` | | close the menu, whatever it shows |
| `symphonyvp.send_key` | `key`: `up`, `down`, `left`, `right`, `ok`, `back`, `menu` | a key to the open menu, as the remote would. Answers `used: false` when the menu is closed |

With more than one box, give `config_entry_id` to say which.

```yaml
action: symphonyvp.show_message
data:
  text: "Dinner is ready"
  seconds: 10
```

## Requirements

- Home Assistant 2026.2 or newer (tested with 2026.2.3 and 2026.12.2).
- Menu pages, keys and menu events need a SymphonyVP image with controller menus. With an
  older image, the settings, sensors, buttons and `show_message` work, and the integration
  logs that the box has no menu API.

## Development

```sh
python3.13 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
```

The tests run the integration against a fake box (`tests/fakebox.py`), an HTTP server on
127.0.0.1 with the endpoints the integration uses.

## Licence

GPL-2.0-or-later, as SymphonyVP. See [LICENSE](LICENSE).
