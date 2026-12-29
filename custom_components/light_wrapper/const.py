"""Constants for Light Wrapper."""

from __future__ import annotations

DOMAIN = "light_wrapper"

# Action to change a group's defaults, targeting its light entity
SERVICE_SET_DEFAULTS = "set_defaults"

# Config entries, their type is stored in entry.data:
# - "Global settings": exactly one (unique_id = its type), its options are the
#   global settings (default transitions)
# - one per light group, its options are the group's settings
# - "Light groups" (up to 0.19): held the groups as subentries; it is split into
#   one entry per group and then removed
CONF_ENTRY_TYPE = "entry_type"
ENTRY_TYPE_GLOBAL = "global"
ENTRY_TYPE_GROUP = "group"
ENTRY_TYPE_GROUPS = "groups"
# Key of a group taken over from the "Light groups" entry (its subentry_id); its
# unique_ids and device identifier are based on it. New groups use the entry_id.
CONF_GROUP_ID = "group_id"
# Keys in the data of an import flow (besides CONF_ENTRY_TYPE)
IMPORT_TITLE = "title"
IMPORT_OPTIONS = "options"
SUBENTRY_TYPE_GROUP = "light_group"

# Entry titles are not translated by Home Assistant, so the title is picked once
# from the system language when the entry is created.
ENTRY_TITLES = {
    ENTRY_TYPE_GLOBAL: {"de": "Globale Einstellungen", "en": "Global settings"},
}

# Setting keys (stored in entry.options)
CONF_DEFAULT_BRIGHTNESS = "default_brightness_pct"
CONF_DEFAULT_COLOR_TEMP = "default_color_temp_kelvin"
CONF_DEFAULT_TRANSITION_ON = "default_transition_on"
CONF_DEFAULT_TRANSITION_OFF = "default_transition_off"

TRANSITION_KEYS = (CONF_DEFAULT_TRANSITION_ON, CONF_DEFAULT_TRANSITION_OFF)
DEFAULT_KEYS = (CONF_DEFAULT_BRIGHTNESS, CONF_DEFAULT_COLOR_TEMP, *TRANSITION_KEYS)

# Apply the defaults even if the group is already on.
# On by default; only a disabled switch (False) is stored.
CONF_APPLY_WHEN_ON = "apply_defaults_when_on"
DEFAULT_APPLY_WHEN_ON = True

# The group only counts as on when all members are on (instead of any member).
# Only a setting in the group's edit dialog, no entity. Off by default;
# only an enabled setting (True) is stored.
CONF_ON_WHEN_ALL_ON = "on_when_all_on"
DEFAULT_ON_WHEN_ALL_ON = False

# Hide the member lights in the UI (entity registry hidden_by=integration),
# like Home Assistant's group helper. Only a setting in the group's edit
# dialog. Off by default; only an enabled setting (True) is stored.
CONF_HIDE_MEMBERS = "hide_members"
# Optional icons of the group light while on / off (stored only when set)
CONF_ICON_ON = "icon_on"
CONF_ICON_OFF = "icon_off"
ICON_KEYS = (CONF_ICON_ON, CONF_ICON_OFF)
DEFAULT_ICON = "mdi:lightbulb-group"
# Workaround for lights that hide their color temperature support while off:
# how long to wait for them to report it after turning on (seconds), and the
# deviation (K) up to which the color temperature counts as applied
RESEND_COLOR_TEMP_TIMEOUT = 10
RESEND_COLOR_TEMP_TOLERANCE = 50
# Area for the group's device; only used when the device is created
CONF_AREA = "area_id"

# Motion control: the group turns on on motion (if it is dark enough) and off
# after a delay without motion. All keys live in entry.options; they are
# collected in a section of the group dialog.
CONF_MOTION_SECTION = "motion"
# The other sections of the group dialog
CONF_LIGHTS_SECTION = "lights"
CONF_DEFAULTS_SECTION = "defaults"
CONF_MOTION_SENSORS = "motion_sensors"
CONF_MOTION_OFF_DELAY = "motion_off_delay"
# Illuminance sensor in the room: it also measures the group's own light, so
# it only decides about turning on
CONF_ILLUMINANCE_SENSOR = "illuminance_sensor"
CONF_ILLUMINANCE_ON = "illuminance_on"
# Illuminance sensor outside: decides about turning on and also turns the
# group off when it gets bright. Only used while the covers are open enough.
CONF_OUTDOOR_SENSOR = "outdoor_illuminance_sensor"
CONF_OUTDOOR_ON = "outdoor_illuminance_on"
CONF_OUTDOOR_OFF = "outdoor_illuminance_off"
# Covers of the room and how far (%) all of them must be open for the
# outdoor sensor to count
CONF_COVERS = "covers"
CONF_COVER_MIN_POSITION = "cover_min_position"
# Up to 0.17.0 there was one sensor with an "in room" setting; a sensor
# outside the room (False) had an off threshold. Migrated on setup.
LEGACY_ILLUMINANCE_IN_ROOM = "illuminance_in_room"
LEGACY_ILLUMINANCE_OFF = "illuminance_off"
# Switch entity to pause the motion control. On by default; only a disabled
# switch (False) is stored.
CONF_MOTION_ENABLED = "motion_enabled"
DEFAULT_MOTION_ENABLED = True
MOTION_DEVICE_CLASSES = ["motion", "occupancy", "presence"]
# Value ranges and start values of the motion settings
MIN_MOTION_OFF_DELAY = 0
MAX_MOTION_OFF_DELAY = 7200
FALLBACK_MOTION_OFF_DELAY = 120
MIN_ILLUMINANCE = 0
MAX_ILLUMINANCE = 100000
FALLBACK_ILLUMINANCE_ON = 30
FALLBACK_OUTDOOR_ON = 500
FALLBACK_OUTDOOR_OFF = 1500
MIN_COVER_POSITION = 0
MAX_COVER_POSITION = 100
FALLBACK_COVER_MIN_POSITION = 50
# A sensor in the room still shows the group's own light for a while after
# the group turned off. During this time (seconds) the value measured before
# the group turned on is used instead.
ILLUMINANCE_SETTLE_TIME = 60
# A group that turns off within this time (seconds) after the motion control
# turned it off counts as turned off by the motion control
AUTO_OFF_WINDOW = 10

# Value ranges for the settings
MIN_BRIGHTNESS_PCT = 1
MAX_BRIGHTNESS_PCT = 100
MIN_COLOR_TEMP_KELVIN = 2000
MAX_COLOR_TEMP_KELVIN = 6500
MIN_TRANSITION = 0.0
MAX_TRANSITION = 10.0
TRANSITION_STEP = 0.1

# Start values of the sliders while no default is stored
FALLBACK_BRIGHTNESS_PCT = 60
FALLBACK_COLOR_TEMP_KELVIN = 3300
FALLBACK_TRANSITION = 0.5

# Wake-up light: before an alarm (timestamp sensor) the group slowly brightens
# from a start to an end brightness and color temperature. All keys live in
# entry.options; they are collected in a section of the group dialog.
CONF_WAKEUP_SECTION = "wakeup"
# Where the alarm comes from: a timestamp sensor (default, not stored) or a
# Sleep as Android device
CONF_WAKEUP_SOURCE = "wakeup_source"
WAKEUP_SOURCE_SENSOR = "sensor"
WAKEUP_SOURCE_SAA = "sleep_as_android"
WAKEUP_SOURCES = [WAKEUP_SOURCE_SENSOR, WAKEUP_SOURCE_SAA]
CONF_WAKEUP_ALARM_SENSOR = "wakeup_alarm_sensor"
# Optional (minutes, only stored when > 0): once a wake-up has started, a new
# alarm time that is less than this much later than the previous one (e.g.
# snooze in a phone's alarm app) does not restart the wake-up light
CONF_WAKEUP_RESTART_JUMP = "wakeup_restart_jump"
# Optional: the wake-up light only starts while this person/tracker is at home
CONF_WAKEUP_PERSON = "wakeup_person"
CONF_WAKEUP_DURATION = "wakeup_duration"
CONF_WAKEUP_BRIGHTNESS_START = "wakeup_brightness_start"
CONF_WAKEUP_BRIGHTNESS_END = "wakeup_brightness_end"
CONF_WAKEUP_COLOR_TEMP_START = "wakeup_color_temp_start"
CONF_WAKEUP_COLOR_TEMP_END = "wakeup_color_temp_end"
# Switch entity to pause the wake-up light. On by default; only a disabled
# switch (False) is stored.
CONF_WAKEUP_ENABLED = "wakeup_enabled"
DEFAULT_WAKEUP_ENABLED = True
WAKEUP_PERSON_DOMAINS = ["person", "device_tracker", "binary_sensor", "input_boolean"]
# Value ranges and start values of the wake-up settings
MIN_WAKEUP_RESTART_JUMP = 0
MAX_WAKEUP_RESTART_JUMP = 60
MIN_WAKEUP_DURATION = 1
MAX_WAKEUP_DURATION = 60
FALLBACK_WAKEUP_DURATION = 30
FALLBACK_WAKEUP_BRIGHTNESS_START = 1
FALLBACK_WAKEUP_BRIGHTNESS_END = 100
FALLBACK_WAKEUP_COLOR_TEMP_START = 2200
FALLBACK_WAKEUP_COLOR_TEMP_END = 4000
# Sleep as Android as the alarm source (only used with that source)
SAA_DOMAIN = "sleep_as_android"
CONF_WAKEUP_SAA_DEVICE = "wakeup_saa_device"
# Brightness reached when the smart wake-up window begins (%)
CONF_WAKEUP_BRIGHTNESS_WINDOW = "wakeup_brightness_window"
# Seconds to reach the end values once the alarm rings
CONF_WAKEUP_RING_TRANSITION = "wakeup_ring_transition"
# What snoozing does: keep going, dim or turn off
CONF_WAKEUP_SNOOZE = "wakeup_snooze"
CONF_WAKEUP_SNOOZE_BRIGHTNESS = "wakeup_snooze_brightness"
# What ending the alarm does: keep the light or turn it off
CONF_WAKEUP_DISMISS = "wakeup_dismiss"
WAKEUP_ACTION_KEEP = "keep"
WAKEUP_ACTION_DIM = "dim"
WAKEUP_ACTION_OFF = "off"
WAKEUP_SNOOZE_ACTIONS = [WAKEUP_ACTION_KEEP, WAKEUP_ACTION_DIM, WAKEUP_ACTION_OFF]
WAKEUP_DISMISS_ACTIONS = [WAKEUP_ACTION_KEEP, WAKEUP_ACTION_OFF]
FALLBACK_WAKEUP_BRIGHTNESS_WINDOW = 40
FALLBACK_WAKEUP_RING_TRANSITION = 60
MAX_WAKEUP_RING_TRANSITION = 300
FALLBACK_WAKEUP_SNOOZE_BRIGHTNESS = 20
# Settings that only the one source uses; kept when the other one is selected
WAKEUP_SENSOR_KEYS = (CONF_WAKEUP_ALARM_SENSOR, CONF_WAKEUP_RESTART_JUMP)
WAKEUP_SAA_KEYS = (
    CONF_WAKEUP_SAA_DEVICE,
    CONF_WAKEUP_BRIGHTNESS_WINDOW,
    CONF_WAKEUP_RING_TRANSITION,
    CONF_WAKEUP_SNOOZE,
    CONF_WAKEUP_SNOOZE_BRIGHTNESS,
    CONF_WAKEUP_DISMISS,
)

# Seconds between two steps of the wake-up light (each step is sent with a
# transition of this length to members that support transitions)
WAKEUP_STEP_INTERVAL = 15

# Events that tell the activity list why a group was switched (see logbook.py)
EVENT_MOTION = f"{DOMAIN}_motion"
EVENT_WAKEUP = f"{DOMAIN}_wakeup"
ATTR_REASON = "reason"
ATTR_SENSORS = "sensors"
ATTR_DELAY = "delay"
ATTR_ILLUMINANCE = "illuminance"
ATTR_ALARM = "alarm"
REASON_MOTION = "motion"
REASON_NO_MOTION = "no_motion"
REASON_BRIGHT = "bright"
# Reasons of the wake-up light (the planned start has none)
REASON_RING = "ring"
REASON_SNOOZE_DIM = "snooze_dim"
REASON_SNOOZE_OFF = "snooze_off"
REASON_DISMISS = "dismiss"
