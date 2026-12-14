"""Constants for the SymphonyVP integration."""

from __future__ import annotations

DOMAIN = "symphonyvp"

DEFAULT_PORT = 80

# The menu owner name this integration publishes its pages under.
MENU_OWNER = "homeassistant"

# Lease on the box: pages go when no call arrives for this long.
LEASE_S = 60
LEASE_RENEW_S = 20

# How long a change on one of our pages waits for us before the box
# reverts it. We wait up to STATE_WAIT_S for the entity's new state.
PENDING_S = 10
STATE_WAIT_S = 3.0

# Long poll timeout asked of the box (it allows up to 60).
EVENTS_TIMEOUT_S = 30

# How often settings and status are read.
SCAN_INTERVAL_S = 10

# The on-screen message area the show_message service uses by default.
OSD_AREA = "homeassistant"
OSD_AREA_DEFAULTS = {"anchor": "top", "lines": 3, "align": "center", "seconds": 5}

CONF_PAGES = "pages"
CONF_PAGE_ID = "id"
CONF_PAGE_TITLE = "title"
CONF_PAGE_ENTITIES = "entities"

# HA bus events.
EVENT_KEY = "symphonyvp_key"
EVENT_MENU_ACTION = "symphonyvp_menu_action"
EVENT_DELAY = "symphonyvp_delay"
EVENT_OUTPUT = "symphonyvp_output"
EVENT_ASPECT = "symphonyvp_aspect"

# Entity domains a menu page may show, and the row each becomes.
ROW_CHOICE_DOMAINS = ("select", "input_select")
ROW_SWITCH_DOMAINS = ("switch", "input_boolean")
ROW_NUMBER_DOMAINS = ("number", "input_number")
ROW_ACTION_DOMAINS = ("button", "input_button", "script", "scene")
ROW_INFO_DOMAINS = ("sensor", "binary_sensor")
MENU_DOMAINS = (
    ROW_CHOICE_DOMAINS
    + ROW_SWITCH_DOMAINS
    + ROW_NUMBER_DOMAINS
    + ROW_ACTION_DOMAINS
    + ROW_INFO_DOMAINS
)

MENU_KEYS = ("up", "down", "left", "right", "ok", "back", "menu")
