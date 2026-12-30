# Light Wrapper for Home Assistant

**English** | [Deutsch](README.de.md)

Combines several physical lights into **one** light entity that behaves like a regular light (on/off, brightness, color temperature, colors, effects, transitions). On top of that, there are optional **defaults** for brightness and color temperature that are used when the light is turned on without parameters, and **default transitions** for turning on and off, either global or per group. Optionally, a group turns on and off by itself with **motion or presence sensors**, taking illuminance sensors in the room and outside and the room's covers into account, and works as a **wake-up light** that brightens slowly before an alarm, from an alarm time sensor or together with **Sleep as Android**.

## Installation

### Via the Marketplace or HACS

HACS is built into Home Assistant as the **Marketplace** (**Settings → Marketplace**); a separate HACS installation is not needed.

The buttons below open the matching page directly in your Home Assistant (via [My Home Assistant](https://my.home-assistant.io); on first use, the page asks for the address of your instance).

**Add the repository and install**

[![Open the repository in the Marketplace or HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=lars-a&repository=light_wrapper&category=integration)

1. Click the button; it opens the Marketplace. When asked whether to add the repository `lars-a/light_wrapper`, confirm with **Add**.
2. Open **Light Wrapper**, click **Download** and select the latest version.
3. Restart Home Assistant.

Without the button, add the repository `https://github.com/lars-a/light_wrapper` (type **Integration**) with **Settings → Marketplace → Add via link**.

**Set up the integration**

[![Set up the integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=light_wrapper)

4. Click the button (or **Settings → Devices & services → Integrations → Add integration → Light Wrapper**) and enter a name, the lights and (optionally) an area and defaults. This adds the first light group; the **Global settings** entry is created along with it.

**Add more light groups**

[![Open the integration](https://my.home-assistant.io/badges/integration.svg)](https://my.home-assistant.io/redirect/integration/?domain=light_wrapper)

5. On the integration page (**Devices & services → Light Wrapper**), use **Add light group**.
   The area is assigned to the group's device when it is created, so the entity IDs are built with the area right away (e.g. `light.kitchen_ceiling`). Later you change the area on the device itself.

The integration page lists one entry per light group and the global settings:

* **A light group**: use **Configure** (gear icon) to change its name, lights and defaults. Each group has its own device. Deleting the entry also removes its device and entities.
* **Global settings**: use **Configure** to change the default transitions for all groups. This entry exists only once; if you delete it, it is created again when you add the next group.

**Upgrading from 0.19 or older:** the light groups used to be listed below one **Light groups** entry. On the first start, each gets its own entry and the old one is removed. Entity IDs, names, areas and history stay. Going back to an older version afterwards is only possible by restoring a backup, so make one before updating.

**Updates**

New versions appear under **Settings → Updates** and in the Marketplace. Restart Home Assistant after updating.

### Manual

Copy the folder `custom_components/light_wrapper` to `<config>/custom_components/light_wrapper`, restart Home Assistant and continue with step 4 ("Set up the integration").

Requires Home Assistant 2026.11 or newer. Light Wrapper 0.21 and older also run on 2026.6.

## What gets created

Each light group gets a device with:

| Entity | Purpose |
|---|---|
| `light.<name>` | The light group |
| `number.<name>_default_brightness` | Default brightness in % (only if enabled) |
| `number.<name>_default_color_temperature` | Default color temperature in K (only if enabled; unavailable if none of the lights supports color temperature) |
| `number.<name>_default_transition_on` | Own transition when turning on, in s (only if enabled) |
| `number.<name>_default_transition_off` | Own transition when turning off, in s (only if enabled) |
| `switch.<name>_apply_defaults_when_on` | Apply defaults even if the group is already on (on by default, see below) |
| `switch.<name>_motion_control` | Pause or resume the motion control (only with motion sensors, on by default) |
| `number.<name>_motion_off_delay` | Off delay of the motion control in s (only with motion sensors) |
| `number.<name>_motion_turn_on_below_room` | Motion only turns on below this illuminance in the room, in lx (only with an illuminance sensor in the room) |
| `number.<name>_motion_turn_on_below_outdoor` | Motion only turns on below this illuminance outside, in lx (only with an outdoor illuminance sensor) |
| `number.<name>_motion_turn_off_above_outdoor` | Turns off above this illuminance outside, in lx (only with an outdoor illuminance sensor) |
| `number.<name>_covers_open_at_least` | How far the covers must be open for the outdoor sensor to count, in % (only with an outdoor sensor and covers) |
| `binary_sensor.<name>_wake_up_light_active` | On while the wake-up light is running (only with a wake-up light) |
| `switch.<name>_wake_up_light` | Pause or resume the wake-up light (only with a wake-up light, on by default) |
| `number.<name>_wake_up_duration` | Duration of the wake-up light in min (only with a wake-up light) |
| `number.<name>_wake_up_light_smart_period_brightness` | Brightness at the start of the smart wake-up period in % (only with Sleep as Android) |
| `number.<name>_wake_up_start_brightness` / `_end_brightness` | Start and end brightness of the wake-up light in % (only with a wake-up light) |
| `number.<name>_wake_up_start_color_temperature` / `_end_color_temperature` | Start and end color temperature of the wake-up light in K (only with a wake-up light; unavailable if none of the lights supports color temperature) |

Entity IDs depend on the system language of Home Assistant; shown here for English.

With the number entities you can change the values from a dashboard or an automation, for example cool and bright during the day, warm and dimmed in the evening. The defaults are enabled or disabled in the group's edit dialog (**Configure**) with the "Use …" toggles; the value itself is set there with a slider.

The range of the default color temperature is the **common range** of all lights with color temperature. With one lamp at 2200–6500 K and another at 2700–5000 K, it goes from 2700 to 5000 K, so every value works for all lamps. Further rules:

* Lights without color temperature are not counted.
* If the lights are not known yet, 2000–6500 K applies. This also affects the form when adding a group, because no lights are selected there yet.
* If the ranges do not overlap at all, the combined range applies.
* If an entered value is outside the range of the selected lights, it is set to the nearest valid value when saving.

## Action `light_wrapper.set_defaults`

Changes the defaults of one or more light groups directly on their light entities, for example in an automation:

```yaml
action: light_wrapper.set_defaults
target:
  entity_id:
    - light.living_room
    - light.hallway
data:
  default_brightness_pct: 40
  default_color_temp_kelvin: 2700
  default_transition_on: 1.5
  default_transition_off: 3
```

* The parameters have the same names as the attributes of the light entity. All are optional, but at least one is required.
* A value sets the default and enables it if needed (the group's number entity is then created). `null` disables the default.
* The color temperature is limited to the common range of the group's lights; transitions are rounded to 0.1 s.
* Only the group's own transitions are changed, not the global ones.

## Global settings

Open the global settings with **Configure** on the **Global settings** entry. They define default transitions for **all** light groups, separately for turning on and off (0–10 s each, in 0.1 s steps). Each enabled transition gets a number entity on the **Light Wrapper global settings** device (`number.light_wrapper_global_settings_default_transition_on` or `…_default_transition_off`).

Each group can set its own value in its edit dialog with "Use own transition …". The group's own value takes precedence; without one, the global value applies, and without either, no transition is sent.

A transition of 0 s is sent explicitly as `transition: 0`. This is not the same as no transition: lamps with their own built-in transition then switch instantly.

## Behavior when turning on and off

* The **"Apply defaults when on"** switch (in the group's edit dialog or as a switch entity) is **on** by default. A `turn_on` **without parameters** then applies the defaults even if the group is already on. Only `transition` may be given in addition. If a brightness or color is included, the normal behavior applies: with the group already on, only the given value changes. So a brightness slider in a dashboard does not reset the color temperature along the way.
* If the switch is **off**, defaults only apply if the group was **off before**. A `turn_on` on a light that is already on then does not change brightness or color.
* The **default brightness** is used if no brightness is given (`brightness`, `brightness_pct`, `brightness_step`, `white`).
* The **default color temperature** is used if no color is given (`color_temp_kelvin`, `hs_color`, `rgb_color`, `xy_color`, `white`, `effect` …). It is only sent to members that support color temperature and is limited to their range.
* If the group was off, both values are checked independently: `light.turn_on` with only `brightness_pct: 30` still applies the default color temperature.
* `transition` and `flash` are always passed through.
* The **default transition** is used for every `turn_on` or `turn_off` without `transition` and without `flash`, even if the group is already on (for example when changing the brightness). It is only sent to members that support transitions.
* Some lights only report their capabilities (color temperature and its range, transitions, effects) while they are on, often not yet right after turning on. Light Wrapper remembers the capabilities each member reports while it is on, also across restarts, and always combines them with what the light currently reports. Removing a light from all groups resets them. Such a light gets the default color temperature and transition once it has been on with Light Wrapper loaded.
* Such lights often also ignore the color temperature in the command that turns them on. Light Wrapper therefore waits until a light that was off reports its color temperature support again (at most 10 s). If it does not show the requested color temperature by then, it gets a second `turn_on` with only the color temperature. This happens in the background; a later command with a color, or turning the group off, cancels it. Lights that report their capabilities while off are not affected.

## Motion control

In the **Motion control** section of the group's dialog you can pick motion or presence sensors (`binary_sensor` with device class motion, occupancy or presence). Without sensors the group has no motion control.

* **Turning on:** when one of the sensors detects motion and the group is off, it turns on, with its defaults and transitions as with a `light.turn_on` without parameters.
* **Turning off:** when none of the sensors has detected motion for the **off delay** (120 s unless set otherwise), the group turns off.
* **Manual control wins:** the motion control only turns off what it turned on itself. If you turn the group (or one of its lights) on yourself, it stays on. If you turn it off while there is motion, it stays off until no motion is detected anymore. Whether the motion control turned the group on is shown in the `turned_on_by_motion` attribute of the light and is kept across restarts.
* **Illuminance sensors** (optional, `sensor` with device class illuminance): there is one for the room and one for outside. Motion only turns the group on when every sensor that counts reports less than its threshold. A sensor that is unavailable counts as dark.
  * **Sensor in the room:** it also measures the group's own light, so it only decides about turning on (**"Turn on below (room)"**, 30 lx unless set otherwise). For a minute after the group turned off, the value measured before it turned on is used, because the sensor may still show the light.
  * **Outdoor sensor:** it has its own threshold for turning on (**"Turn on below (outdoor)"**, 500 lx unless set otherwise). During motion, the group also turns off when it reports more than **"Turn off above (outdoor)"** (1500 lx unless set otherwise; must be greater than the turn-on threshold). It turns on again when it gets dark enough during motion.
* **Covers** (optional, only with an outdoor sensor): the outdoor sensor only counts while all covers are open at least **"Covers open at least"** (50 % unless set otherwise; 0 %: the covers do not matter). Otherwise it is ignored: it counts as dark, and the group is not turned off because it is bright. The position comes from the cover's `current_position`; a cover without a position counts as 100 % while it is `open` and as 0 % otherwise. Unavailable covers are not counted. The sensor in the room is not affected by the covers.
* **Update from 0.17:** a sensor marked as "not in the room" becomes the outdoor sensor, with its thresholds and number entities (their entity IDs stay).
* The **"Motion control"** switch pauses the motion control without changing its settings; a running off delay is cancelled. The off delay and thresholds can be changed with their number entities without a reload.

## Wake-up light

In the **Wake-up light** section of the group's dialog, **Source** decides where the alarm comes from; the dialog only shows the fields of the selected source, and the settings of the other one are kept.

* **Alarm time sensor** (default): pick a `sensor` with device class timestamp, for example the next alarm of the Home Assistant companion app. Without a sensor the group has no wake-up light.
* **Sleep as Android**: pick the device of the [Sleep as Android integration](https://www.home-assistant.io/integrations/sleep_as_android/); see below.

The following applies to the alarm time sensor. Sleep as Android shares the values (duration, brightness, color temperature), the person at home, the "Wake-up light" switch and the rules "only when off" and "turning off".

* **Process:** the **duration** (1–60 min, 30 unless set otherwise) before the alarm, the group turns on with the **start brightness** and **start color temperature** and changes step by step (every 15 s, with a transition for lights that support it) to the **end brightness** and **end color temperature**, which it reaches at the alarm time. Afterwards it stays on. The color temperature only goes to lights that support it (limited to their range).
* **Only when off:** if the group is already on at the start time (for example because you are already awake), the wake-up light does not start. A group that is still on from a previous wake-up counts as off.
* **Turning off** the group stops a running wake-up light. Whether it is running is shown in the `wakeup_active` attribute of the light; a wake-up light that was running before a restart continues.
* **Person at home** (optional, `person`, `device_tracker`, `binary_sensor` or `input_boolean`): the wake-up light only starts while it is `home` or `on`. Checked at the start time.
* **Alarm changes:** a new alarm time schedules the wake-up light again. If its window has already begun, it starts at once at the point it would have reached by now. If the sensor becomes unavailable (no alarm set), a scheduled wake-up light is cancelled.
* The **"Wake-up light"** switch pauses the wake-up light without changing its settings (for example during holidays): a running wake-up stops, and none starts while it is off. Switched on again during the window, it starts at once. Duration, brightness and color temperature can be changed with their number entities without a reload; a running wake-up continues with the new values.
* **Restart on a jump of** (optional, 0–60 min): a phone's alarm moves forward when you snooze and only jumps to the next day when you dismiss the alarm. Once the wake-up light has started, a new alarm time that is less than this much later than the previous one is ignored, so snoozing does not restart it. Without this value (0) every new alarm time restarts the wake-up light from the start values.

### With Sleep as Android

Set up the webhook as described in the integration's documentation and enable the events for alarms and the smart wake-up in the app.

* **Smart wake-up period:** Sleep as Android announces it 45 minutes ahead. The **duration** then counts back from the start of the period (45 min at most), where the **brightness at the start of the smart period** (40 %) is reached; from there it goes on to the end values at the alarm time.
* **No smart alarm** (or the announcement is missing): the wake-up light starts the duration before the alarm, as with a sensor.
* **Alarm rings:** also when it rings early, the end values are reached within the **transition when the alarm rings** (60 s).
* **Snoozing:** keep the light going (default), dim it to a brightness of its own (the color temperature stays) or turn it off. When the alarm rings again, it goes to the end values.
* **Alarm dismissed:** keep the light on (default) or turn it off. Skipping the alarm, or turning it off before it rings, ends the wake-up light too.
* **Turned off by hand:** the group stays off until this alarm is dismissed, also after snoozing.
* The wake-up light lasts (`wakeup_active`) until the alarm is dismissed, at most one hour after the last alarm event.

## Activity

When the motion control switches or the wake-up light starts, Home Assistant's activity list names the reason, for example "motion control: motion at Hallway", "motion control: no motion for 120 s", "motion control: bright enough outside (1600 lx)" "wake-up light (alarm at 07:00)" or, with Sleep as Android, "wake-up light: alarm is ringing", "wake-up light: snoozing" and "wake-up light: alarm dismissed". The state changes of the group and its lights are attributed to this entry. The texts are German if Home Assistant is set to German, otherwise English. For your own automations there are the matching events `light_wrapper_motion` and `light_wrapper_wakeup`.

## Group state

* **On** as soon as at least one member is on; **unavailable** if all members are unavailable.
* With **"On only when all lights are on"** (in the group's edit dialog, off by default), the group is only on when all members are on. Members that are unavailable or unknown are not counted. While only some members are on, the group counts as off, so a `turn_on` applies the defaults as when switching on.
* Brightness, color temperature and colors are the average of the members that are on.
* Supported color modes and features are the union of all members. The current color mode is the most common one among the members that are on.
* The `entity_id` attribute lists the members, as with regular groups.
* With **"Hide members"** (in the group's edit dialog, off by default), the group's lights are hidden in the UI, like with group helpers. They are shown again when the setting is turned off, when a light is removed from the group, or when the group is deleted or disabled. Lights you hid yourself stay hidden.
* **Disabling a group:** use ⋮ → **Disable** on the group's entry (or on its device); this disables all of the group's entities. While it is disabled, the group's lights are shown again (unless another enabled group hides them), and they are hidden again once it is enabled.
* **"Icon when on"** and **"Icon when off"** (in the group's edit dialog, optional) set the group light's icon for each state; the off icon is also used while the state is unknown. If one is not set, the default icon `mdi:lightbulb-group` is used. An icon you set on the entity itself takes precedence.
* The group's active defaults are also shown as attributes of the light entity (`default_brightness_pct`, `default_color_temp_kelvin`, `default_transition_on`, `default_transition_off`). Global transitions do not appear there.

## Missing entities

If a light, sensor, cover or person set in a group is deleted, renamed or disabled, an issue appears under **Settings → Repairs**, one per group, naming the group and its area and listing those entities, with a link to the group's entry. Edit the group or restore the entities; the issue then disappears by itself. Entities that are only unavailable (for example a light switched off at the wall) are not reported, and neither are disabled groups.

## Debug logging

To see what the integration does (commands sent to the lights, defaults and transitions applied, the second color temperature command, remembered capabilities, hidden members, missing entities, reloads, decisions of the motion control and the wake-up light, the events of Sleep as Android), enable **Enable debug logging** on the integration's page, or add this to `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.light_wrapper: debug
```

## License

[MIT](LICENSE)
