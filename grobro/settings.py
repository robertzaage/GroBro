"""All GroBro options, read once from the environment.

The Home Assistant add-on exports its options as environment variables (see run.sh), the
container image takes them directly. Modules read them as ``settings.<NAME>`` at runtime, so
tests can patch a single place.
"""

import os


def env_bool(name: str, default: bool = False) -> bool:
    """Read a boolean option, accepting true/false in any case."""
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() == "true"


def env_int(name: str, default: int) -> int:
    """Read an integer option, falling back to the default if it is missing or invalid."""
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def parse_growatt_cloud(raw: str) -> tuple[str, bool, set[str]]:
    """Parse GROWATT_CLOUD: "true" forwards all devices, a comma-separated list only these serials."""
    value = (raw or "").strip()
    if value.lower() == "true":
        return "true", True, set()
    if value.lower() in ("", "false"):
        return "false", False, set()
    serials = {serial.strip() for serial in value.split(",") if serial.strip()}
    return value, bool(serials), serials


def parse_max_bat(raw: str) -> int | str:
    """Parse MAX_BAT: a fixed number of battery packs or "auto"."""
    try:
        return int(raw)
    except (TypeError, ValueError):
        return raw


# General
LOG_LEVEL = os.getenv("LOG_LEVEL", "ERROR").upper()
MQTT_CLIENT_SUFFIX = os.getenv("MQTT_CLIENT_SUFFIX", "")
# Persistent storage for device configs, the value cache and message dumps.
# The HA add-on maps this via addon_config, plain Docker needs a volume.
CONFIG_DIR = os.getenv("CONFIG_DIR", "/config")
DUMP_MESSAGES = env_bool("DUMP_MESSAGES")
DUMP_DIR = os.path.join(CONFIG_DIR, "dump")

# Growatt Cloud forwarding
GROWATT_CLOUD, GROWATT_CLOUD_ENABLED, GROWATT_CLOUD_FILTER = parse_growatt_cloud(os.getenv("GROWATT_CLOUD", "false"))
GROWATT_CLOUD_CONFIG_FILTER = env_bool("GROWATT_CLOUD_CONFIG_FILTER")

# Built-in device broker: GroBro opens the TLS port for the dataloggers itself, instead of
# connecting to Mosquitto or EMQX (SOURCE_*). See grobro/broker.
DEVICE_BROKER = os.getenv("DEVICE_BROKER", "external").strip().lower()
if DEVICE_BROKER not in ("external", "builtin"):
    DEVICE_BROKER = "external"
DEVICE_BROKER_PORT = env_int("DEVICE_BROKER_PORT", 7006)
# Certificate and key (PEM). Empty: a self-signed certificate in CONFIG_DIR, enough for devices
# set to an IP address.
DEVICE_BROKER_CERT = os.getenv("DEVICE_BROKER_CERT", "").strip()
DEVICE_BROKER_KEY = os.getenv("DEVICE_BROKER_KEY", "").strip()
# Serials allowed to connect, comma separated. Empty: every device.
DEVICE_BROKER_ALLOW = {s.strip().upper() for s in os.getenv("DEVICE_BROKER_ALLOW", "").split(",") if s.strip()}

# Home Assistant
HA_BASE_TOPIC = os.getenv("HA_BASE_TOPIC", "homeassistant")
# Availability of GroBro itself, set to offline on stop and by the MQTT last will.
# One per instance (MQTT_CLIENT_SUFFIX), an instance going down mustn't affect the others.
BRIDGE_AVAILABILITY_TOPIC = f"{HA_BASE_TOPIC}/grobro/bridge{('_' + MQTT_CLIENT_SUFFIX) if MQTT_CLIENT_SUFFIX else ''}/availability"
# Home Assistant announces its (re)start on this topic
HA_STATUS_TOPIC = f"{HA_BASE_TOPIC}/status"
PUBLISH_SENSORS_RETAINED = env_bool("PUBLISH_SENSORS_RETAINED")
DEVICE_TIMEOUT = env_int("DEVICE_TIMEOUT", 0)
AVAILABILITY_SENSOR = env_bool("AVAILABILITY_SENSOR")
MAX_SLOTS = env_int("MAX_SLOTS", 1)
MAX_BAT = parse_max_bat(os.getenv("MAX_BAT", "auto"))
FILTER_DATA_GLITCHES = env_bool("FILTER_DATA_GLITCHES")
KEEP_BATTERY_POSITION = env_bool("KEEP_BATTERY_POSITION")
# Opt-in: fill in values missing from a payload from the last known ones and
# restore them after a restart
KEEP_LAST_VALUES = env_bool("KEEP_LAST_VALUES")
AUTO_TIME_SYNC = env_bool("AUTO_TIME_SYNC")
# Read all holding and config registers of every device periodically, in minutes (0 = off).
# Hourly by default: the reads are spaced, and without them the controls stay unknown.
# Devices don't send their settings by themselves, without it they are only read on request.
READ_ALL_MIN_INTERVAL = 5
READ_ALL_INTERVAL = env_int("READ_ALL_INTERVAL", 60)
if 0 < READ_ALL_INTERVAL < READ_ALL_MIN_INTERVAL:
    READ_ALL_INTERVAL = READ_ALL_MIN_INTERVAL
# Delay of the first read after a device sent its first values
READ_ALL_FIRST_DELAY = 30
# Meter readings for the Smart Mode of a NOAH or NEXA, from a topic on the Home Assistant broker
METER_TOPIC = os.getenv("METER_TOPIC", "").strip()
METER_JSON_PATH = os.getenv("METER_JSON_PATH", "").strip()
METER_DEVICE = os.getenv("METER_DEVICE", "").strip()
METER_INVERT = env_bool("METER_INVERT")
# Update entity for container installs (contacts GitHub once a day). run.sh marks the add-on,
# where Home Assistant shows add-on updates itself.
UPDATE_CHECK = env_bool("UPDATE_CHECK")
RUNNING_AS_ADDON = env_bool("GROBRO_ADDON")
TIME_SYNC_HOURS = (0, 12)
# With AUTO_TIME_SYNC, a device that sends again after this pause gets its clock set right away.
# A NEO falls back to a stale time when it starts in the morning and never resets its daily counters.
TIME_SYNC_WAKE_GAP = 15 * 60
