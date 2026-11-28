### Breaking Changes
+ The add-on now only runs on 64-bit systems (`aarch64`, `amd64`), like Home Assistant itself since 2025.12. The container image is still built for 32-bit ARM as well

### New Features
+ GroBro has a new logo: your devices as metro lines that meet at GroBro and run on to Home Assistant, under a lofi sunset
+ Tidier device pages: unclear entity names are fixed (e.g. `Grid voltage L1`) and technical values like bus voltages are hidden for new installs. Existing installs keep their entities
+ The `Status` sensor now shows readable fault texts for SPH and SPA inverters and fault and warning texts for SPF devices, e.g. `Fault – PV isolation low (26)`
+ SPF devices now get the combined `Status` sensor too
+ Devices behind a datalogger now show the serial of their inverter in Home Assistant, detected inverters show their exact family (e.g. `MOD TL3-XH`) as model
+ Added a GroBro device to Home Assistant. It shows the GroBro version, the connection to the device broker, the devices GroBro receives data from with their detected type and last message, and decoding errors. Your Growatt devices are shown as connected through it
+ Added a `Create Support Bundle` button to the GroBro device. It writes an anonymized file with the last messages and values of your devices to the `support` folder of the config folder, ready to attach to an issue. Serials are masked and messages with network settings are left out
+ NOAH and NEXA can now use the readings of any meter in Home Assistant for their `Smart Mode` through the new `Smart Meter Reading` control, so no Growatt smart meter is needed. This is experimental, see the [guide](HOME_ASSISTANT.md#smart-meter-readings-for-noah-and-nexa) before using it
+ NEXA time slots can now be limited to weekdays with one switch per day. With all days off the slot is active every day. This is experimental
+ NEXA devices now expose the alarm and protection state of each battery pack, the battery faults and the smart plug connection and power
+ Added experimental SPF controls for output priority, charge priority, max charge current, AC charge current, generator charge current, the buzzer and the battery SoC to switch to grid, back to battery and to cut off. The SoC controls assume a lithium battery, the current ranges follow the SPF 6000 ES PLUS manual (#241)
+ SPH and SPA devices now expose the backup output (EPS) frequency, voltage, current, power and load
+ Sensors are now shown with the precision the device reports, e.g. `230.1 V` instead of `230.10000001 V`
+ Added a guide for the Energy dashboard, the smart meter readings and the support bundle, and the supported devices list now shows which values and controls are confirmed and which are experimental
+ Added the `READ_ALL_INTERVAL` option. It reads all settings of your devices every given number of minutes, like the `Read All Values` button, and once shortly after a device sends its first data, so your controls always show the current values without an automation
+ NOAH and NEXA can take the meter readings for their `Smart Mode` straight from an MQTT topic, e.g. of a Shelly or Tasmota, with the new `METER_TOPIC`, `METER_JSON_PATH`, `METER_DEVICE` and `METER_INVERT` options. No automation needed, GroBro stops passing old readings when the meter goes silent. This is experimental
+ The GroBro device shows the certificate of the device broker: whether the root certificate is included, the key type and when it expires, so a broken renewal shows up before your devices disconnect
+ The support bundle now contains the last 300 log lines and the last 50 messages per device. Broker hosts, user names and IP addresses in the log lines are masked
+ Container installs can show an update entity on the GroBro device when a new release is available with `UPDATE_CHECK=true`. It's off by default, because GroBro then asks GitHub once a day
+ The add-on now installs and updates from a prebuilt image instead of building on your Home Assistant, starting with the next release

### Bug Fixes
+ Fixed `GROWATT_CLOUD=True` (capitalized) not forwarding anything in the container image
+ Fixed a crash of the Home Assistant connection when changing a TL-XH or MOD time slot while another setting of the same slot has an unknown value
+ Fixed wrong and outdated add-on option descriptions, e.g. `DEVICE_TIMEOUT` is the time without data until a device is shown as unavailable, and typos in the German translation
+ Fixed Home Assistant deleting and recreating devices behind a ShineWiFi-X or another generic datalogger after a GroBro restart, which lost renamed entities and areas. Detected devices are now remembered in the config folder
+ Fixed `KEEP_LAST_VALUES` restoring old power values after a restart for devices behind a generic datalogger
+ Fixed quick changes of time slot settings overwriting each other, e.g. changing mode and enable of a slot within a second
+ Fixed devices staying available with their last values when GroBro is stopped or updated
+ Fixed one GroBro instance going offline making the devices of another instance unavailable when `MQTT_CLIENT_SUFFIX` is used
+ Fixed NOAH and NEXA devices being recreated in Home Assistant when a message didn't report the battery count
+ Fixed GroBro no longer passing anything to Home Assistant after an invalid command

## v3.0.0

### Breaking Changes
+ The MOD register map was rebuilt on the standard 3000 register layout shared with MIN and TL-XH inverters. Most MOD values were read from wrong registers before, so their values change. The `Temperature` sensor was removed, use `Temp1` instead (#213)
+ Devices behind a ShineWiFi-X datalogger (`VWQ` serial) are now identified by the serial of their inverter. Single-phase inverters get the TL-XH map instead of the MOD map, so their entities change. Home Assistant may keep entities of the old map as unavailable, remove them once after updating (#251)
+ XH2 battery voltage, current, SOC, charge and discharge power and lifetime battery energy are now read from the first battery (BDC1). Before, the values of the second battery were used (#251)
+ The NEXA work mode value `2` is now shown as `Smart Mode` instead of `Grid First`, matching the slot modes. Automations comparing the old state need to be updated (#251)
+ The TL-XH BMS status is now shown as text (e.g. `Charging`, `Idle`) instead of a number. Automations comparing the old number need to be updated
+ The NEXA `Default Smart Mode Enabled` switch was replaced by a `Default Mode` select (Load First, Battery First, Smart Mode). Register 321 is the default work mode, the switch could only set Battery First (#251)
+ Device configs, the value cache and message dumps are now stored in `/config`. The add-on uses its own `addon_config` folder and no longer maps `/share`, old dumps in `/share/GroBro/dump` are not moved. Container users should mount a volume at `/config` (e.g. `--volume ./grobro-config:/config`) to keep this data across restarts (#233)
+ The `DUMP_DIR` option was removed, dumps are written to `/config/dump` (#233)
+ An add-on `SOURCE_MQTT_CA_FILE` / `TARGET_MQTT_CA_FILE` pointing to `/share` no longer works. Move the CA file into the add-on config folder and set a relative path, it is resolved against `/config` (#233)

### New Features
+ GroBro now republishes its devices and their last values when Home Assistant restarts, and marks all devices as unavailable when GroBro itself goes offline
+ Added a combined `Status` sensor showing the inverter status together with the derating reason and fault code, e.g. `Normal – Grid voltage high`
+ Devices behind dataloggers GroBro doesn't know yet are now identified by the serial of their inverter. This adds experimental support for MIN/MIC TL-X, MIN TL-XH, MOD/MID TL3-XH, MOD TL3-HU, MAX TL3 and WIT inverters
+ Added experimental support for SPH and SPA storage inverters, including priority, charge and discharge settings and time slots for Grid First, Battery First and Load First
+ Added battery controls for TL-XH and MOD inverters: charge and discharge rate, stop SOC, AC charge, 9 time slots and peak shaving. These write directly to the battery settings of your inverter and are not verified on real devices yet, please test them carefully
+ Added export limit controls for TL-XH, MOD and SPH inverters
+ MOD inverters now expose grid import and export, load, per PV energy, battery values and the inverter on/off switch and power limit
+ If the inverter serial is unknown too, GroBro asks the device for its device type code as second signal
+ Added NEXA controls for AC couple, always on and export limitation, and the NEXA fault words as diagnostic sensors
+ SPF devices now expose export to grid, PV2 energy, generator energy, power and voltage, battery charge energy and the total charge and discharge current
+ SPH devices now expose battery current, capacity, cycle count, state of health and cell voltages as well as derating mode and fault code
+ Added an AFCI (arc fault detection) status sensor for NEO, TL-XH and MOD inverters
+ Added `AUTO_TIME_SYNC` option (default: off). When enabled, GroBro synchronizes the clock of your devices at 00:00 and 12:00
+ Added `KEEP_LAST_VALUES` option (default: off). When enabled, values missing from a device's data (e.g. a disconnected battery) keep their last known value instead of showing `unknown`, and values like SOC and status are restored after a GroBro restart. Live readings like power drop to 0 when the device stops reporting and are not restored after a restart. Absent temperature sensors show `unknown`, energy counters are not affected (#233)
+ Added Spanish, French and Dutch translations of the add-on configuration
+ Firmware, serials, Wi-Fi signal and the device type are now diagnostic entities, MQTT and interval settings are configuration entities (#212)
+ `PUBLISH_SENSORS_RETAINED` is now configurable in the add-on UI. It already existed as an environment variable, but the add-on never passed it through (#249)
+ Reworked README and documentation, added a list of supported devices and a hint for dataloggers that only work with EMQX (#213, #220)

### Bug Fixes
+ Fixed Home Assistant deleting and recreating every GroBro device after a GroBro restart, which could reset renamed entities and other customizations
+ Fixed SPF status 1 showing `(No Use)` and added the missing status 13-30. Derating modes are now shown as readable text and include 17-21
+ Fixed SPF AC input power showing huge values instead of negative ones
+ Fixed the missing description of the time zone option in the German add-on UI
+ Fixed NOAH battery 2-4 entities being created after every GroBro restart and then reported as orphaned (e.g. by Spook). With `MAX_BAT=auto` the highest detected battery count is now saved and only grows, until it is known a single battery is assumed. Entities of batteries above this count (or `MAX_BAT`) are now removed from Home Assistant, which also cleans up existing orphans. A disconnected battery keeps its entities (#249, #233)
+ Fixed XH2 and MOD output power and phase currents showing huge values instead of negative ones

## v2.8.3

### New Features
+ NEXA devices now expose smart meter connection and power, off-grid mode, off-grid voltage, battery current, inverter temperature and the daily battery charge, battery discharge and AC output energy

### Bug Fixes
+ Fixed NEXA on-grid power, off-grid current and power, grid current and inverter voltages using wrong scaling. The former `Register No 110`, `111`, `112`, `114` and `117` sensors now have proper names and units, existing entities are kept
+ NEXA energy counters are now read as 32 bit values, so they no longer wrap around at 6553.5 kWh
+ Fixed SPF apparent power and battery discharge power only reading the upper half of their 32 bit values
+ Fixed NEO and XH2 BMS battery current showing huge values instead of negative ones
+ Fixed the NOAH and NEXA update interval being shown in minutes although the device uses seconds (#248)

## v2.8.2

### New Features
+ Added optional certificate and hostname verification for the source and target MQTT connections (`SOURCE_MQTT_TLS_VERIFY`, `SOURCE_MQTT_CA_FILE`, `TARGET_MQTT_TLS_VERIFY`, `TARGET_MQTT_CA_FILE`). It is disabled by default, so existing setups keep working unchanged (#247)
+ NOAH devices now expose PV1 temperature, PV2 temperature, system temperature and battery state of health (#242)
+ NEXA devices now expose the temperatures of battery packs 2-4 (#240)
+ Added a Power+ switch for NEXA. It raises the output power limit of the device from 800W to 1000W, and slot power can now be set up to 1000W as well (#229)
+ NEXA devices now expose the battery heater state (#153)
+ Added an MQTT and network troubleshooting guide (#246)

### Bug Fixes
+ Fixed the NOAH heater state always showing "Off". It is now read from register 14, which reports one bit per battery pack whose heater is running (#153)
+ Fixed Home Assistant controls silently stopping to work after the MQTT broker was restarted or the connection dropped. The command topic subscriptions are now re-established on every reconnect (#242)
+ Fixed NEXA PV1-PV4 and system temperatures always showing around 28 °C. They are now scaled like the battery temperatures (#240)
+ Absent temperature sensors (e.g. an unused PV input or a missing battery pack) now show as unknown instead of -273.1 °C
+ Fixed the ISRG Root X2 download link in the configuration guide (#235)

## v2.8.1

### Breaking Changes
+ NOAH and NEXA slot modes are now select entities and slot start/end times are now time entities instead of numbers. Home Assistant creates them with new entity IDs, so automations and dashboards using the old `number.*` slot entities need to be updated (#211, #222)
+ NEXA serial number parts 1-4 are no longer published as separate sensors. Use the existing serial number sensor instead (#215)

### New Features
+ Added initial support for MOD-series inverters
+ Added an Inverter Power switch for NEO inverters (register 0). It turns the inverter fully off, which the output power limit can't do because of its ~30 W floor (#188)
+ Added Wi-Fi signal strength sensors for NEO (#227), NOAH and NEXA (#223)
+ Added firmware sensors for NOAH and NEXA, plus a combined firmware version matching the one shown in ShinePhone (#206, #231)
+ Added the MQTT IP config register (17) for all device families
+ NEXA default output power can now be set up to 1000W (#229)
+ NEXA 2000 0xFE19 config messages are now parsed (#216)
+ The 0x6F64 smart meter message is no longer EcoTracker-specific and now also works for other meters like Shelly (#218)
+ Debug logging now includes decrypted messages forwarded from the Growatt Cloud and the full EcoTracker payload (#204, #208)
+ Passwords are now masked in the add-on configuration UI and successful MQTT connections are logged as INFO (#232)

### Bug Fixes
+ Fixed NEO output power limit sometimes showing "unknown". Confirmed writes from the Growatt Cloud are now synced to Home Assistant and holding register states are retained (#228)
+ Fixed config read responses including trailing protocol data in their state value (#227)
+ Fixed handling of the hourly holding register dump (message type 0x0103) (#198, #225)
+ Fixed wrong offsets of the NOAH firmware version parts (#210)
+ Fixed the description of the NEXA Default Smart Mode Enabled switch (#224)
+ Updated the configuration guide for the latest ShinePhone app (#220)

## v2.7.5

### Bug Fixes
+ Reverted the 0x0103 holding register dump handler introduced in v2.7.3. It caused all-zero sensor readings for some users, disturbing automations. The original warning messages from unknown message type 259 will reappear in logs (#198)

## v2.7.4

### Bug Fixes
+ Fixed v2.7.3 regression: 0x0103 dumps no longer publish invalid config values like `charge_limit: 0` (#198)

## v2.7.3

### New Features
+ Added `KEEP_BATTERY_POSITION` option (default: off). When enabled, GroBro tracks NOAH battery serial numbers across position changes and logs a warning if the inverter stack re-enumerates and a battery moves to a different slot (#196)

### Bug Fixes
+ Fixed NEXA and NOAH devices crashing the parser every hour when sending holding register dumps (message type 0x0103) (#198)
+ Fixed NEXA household load sensors showing wrong values when the load is negative (e.g. exporting to grid). The registers are now parsed as signed values (#195)

## v2.7.2

### New Features
+ NEO 2000 inverters (4 MPPT inputs) now expose PV3 and PV4 voltage, current, and power sensors. Detection is automatic - GroBro compares total PV power against individual MPPT sums at runtime. No configuration needed (#182)
+ Added TL-XH2 inverter support (ZGQ serial prefix). The XH2 family shares the NEO register map and exposes grid import/export power, load power, battery state, BMS telemetry, and diagnostic sensors with XH2-specific names and publish defaults (#185)

### Bug Fixes
+ Added missing device class `battery` to individual battery SOC sensors for NOAH and SPF devices, so they display with colored badges in Home Assistant (#181)
+ Fixed NOAH battery devices being merged into one in Home Assistant. All NOAH devices report the same non-unique MAC address (`AA:BB:CC:DD:EE:XX`), which caused Home Assistant's device registry to treat them as the same device. The MAC is now validated and masked MACs like this are rejected and no longer used for device matching (#178)
+ Fixed missing TZ definition in German translation (#183)
+ Fixed `MAX_BAT=auto` showing phantom empty batteries, battery count is now read from the device's own `bat_cnt` register instead of relying solely on serial-number register presence (#187)

## v2.6.2

### New Features
+ `MAX_BAT=auto` is now the default. The number of battery packs is detected automatically. You can still override with `MAX_BAT=1`, `MAX_BAT=2`, etc.
+ Battery serial numbers are now combined into a single sensor per battery (`Bat2/3/4 Serial`) instead of 4 separate part-sensors. Battery 1 uses the device serial ("Device SN").
+ PTQ inverters (NEO 1000M-X via LoRa) behind ShineWeLink dongles are now extracted from config messages and registered as separate NEO devices in Home Assistant, with modbus data routed to them automatically.

### Bug Fixes
+ Fixed MQTT topic serial containing control characters being used as HA device identifier
+ Fixed ShineWeLink config messages (type 0x0129, function 0x29) being silently dropped

## v2.5.2

### Bug Fixes
+ Fixed NOAH FE19 config messages using the config's serial number (data logger serial) as HA device identifier instead of the MQTT topic serial. This caused multiple devices behind a shared data logger to be merged into one device in Home Assistant (#178)

## v2.5.1

### Bug Fixes
+ Fixed regression where NOAH message dispatcher consumed ALL device types' function 3 (holding register) and function 16 (preset multiple) messages, causing them to never reach the modbus parser. This broke NEO, NEXA, and SPF devices that send these function codes.

## v2.5.0

### New Features
+ Added `MAX_BAT` environment variable to control how many battery packs appear in Home Assistant. For example, `MAX_BAT=1` hides all but the first battery module. Set it to match how many batteries your system actually has.
+ Added `FILTER_DATA_GLITCHES` option (default: off) to prevent glitches on total_increasing sensors after a device reconnects (#154)
+ Added 37 missing NOAH input registers: PV1/PV2 temperature, battery SOH, PV3/PV4 voltage/current/temperature, battery 1 serial number, all battery warning and protection statuses, work mode, charging status/power, fault status, AC couple statuses, CT/grid/household load registers, system temperature, and cell voltage limits
+ Parser now supports the `mult` field (in addition to `float_options`) for simpler register definitions
+ Added support for ShineWeLink-X2 data loggers (RAQ serial prefix). These dongles bridge LoRa-connected inverters like the NEO 1000M-X into MQTT. Their messages are now properly routed, including config telemetry (firmware version, serial number).
+ Added parser for new message type `0x6F64` (EcoTracker JSON data). EcoTracker sensor data is now forwarded to HA instead of being silently dropped (#176)

### Bug Fixes
+ Fixed missing `device_class: voltage` for Output Voltage sensor
+ Removed duplicate `out_voltage` register definition
+ Added `VENDOR_100` to modbus function enum and downgraded unknown function log from INFO to DEBUG to reduce log noise (#176)
+ Fixed NOAH config messages (FE19) not being processed - firmware version, serial number and other device info are now properly saved in Home Assistant

## v2.4.0

### New Features
+ Added NEXA register to allow grid charging

### Bug Fixes
+ Fixed wrong NEXA battery 1 temperature reading (#162)
+ Fixed bug which always blocks config messages from Growatt cloud

## v2.3.0

### New Features
+ Added most of the NEXA 2000 config and holding registers that were still missing (#157)
+ Improved logging for MQTT config (#55)

### Bug Fixes
+ NEXA: "Battery Count" and "Battery Cycle Count" should be INT, not FLOAT (#161)

## v2.2.0

### Bug Fixes
+ Fixed NOAH battery temperature accuracy by correcting offsets and mapping
+ Fixed NOAH battery temperature display to show "unknown" instead of stale data when offline
+ Fixed missing `AVAILABILITY_SENSOR` configuration in the Home Assistant add-on (#132)
+ Fixed message parsing order to prevent read from wrong parser
+ Improved logging for configuration read responses and general system events

### New Features
+ Added `GROWATT_CLOUD_CONFIG_FILTER` option to prevent the Growatt Cloud from remotely changing datalogger settings (#38)
+ Added interactive control features: Datalogger restart button and Time Synchronization button (#122) and (#81)
+ Added ability to configure the data reporting interval
+ Added configurable MQTT Client IDs to allow running multiple GroBro instances in parallel (#142)
+ Added support for reading configuration messages and updated all register maps with config controls
+ Enhanced UI with updated control icons for configuration settings
+ Added `TZ` option to HA-Addon to set the desired time zone for logging (#149)

## v2.1.0

### Bug Fixes

+ Fixed pydantic warnings on startup
+ Continue with local message processing if cloud forwarding fails
+ Fixed object_id deprecated messages in HA

### New Features

+ Added support for SPF models (via Shine WiFi X dongle)
+ Added smart mode (NOAH) which works only in connection with Growatt cloud again
+ Extended NOAH device infos
+ Added option to expose device availability via dedicated online sensor and to send sensor states retain via MQTT

## v2.0.1

### Bug Fixes

+ Subscribe to MQTT topic again after broken connection

### New Features

+ Added possibility to select the smart mode for slots of a NOAH

## v2.0.0

⚠️ This is a major release with **breaking changes**. Please read carefully before upgrading.
+ Double-check and **update your configuration**
+ Remove any old Growatt devices from Home Assistant if you experience problems

### Breaking Changes

+ **Home Assistant auto-discovery** is now **device-based** (was previously global).
+ The following environment variables have been **deprecated**:
  + `REGISTER_FILTER` → replaced by automatic device detection and is removed
  + `ACTIVATE_COMMUNICATION_GROWATT_SERVER` → replaced by `GROWATT_CLOUD` with optional **selective forwarding** per device serial
+ **Sensor names may have changed**, and **additional sensors were added**.  

### New Environment Variables

+ `GROWATT_CLOUD`: Enables Growatt cloud communication with **selective forwarding**
+ `DEVICE_TIMEOUT`: Marks device as inactive after a specified timeout without data
+ `MAX_SLOTS`: Sets number of Home Assistant control timeslots for **NOAH batteries**

### New Features

+ Full codebase refactor
+ **Control support** for Inverters and Batteries
+ Added support for **NEXA-series batteries**

## v1.7.4

+ Enabled automatic selection of the correct register map based on device ID, deprecating the user-unfriendly `REGISTER_FILTER` variable.
+ Replaced `ACTIVATE_COMMUNICATION_GROWATT_SERVER` with `GROWATT_CLOUD`, enabling selective message forwarding via a comma-separated list.

## v1.7.3

+ Fix #52: missing ssl import in ha client

## v1.7.2

+ Fix broken shebang in run.sh
+ Add missing jq dependency in docker build

## v1.7.0
+ Introduced semantic versioning.
+ Refactoring for a new modular design.
+ Added a new unavailability option.

## v1.6
+ Large update of NOAH mappings.
+ Small fixes in message detection.

## v1.5
+ Updated the NOAH and NEO mappings.
+ Added a new message dump option, DUMP_MESSAGES=True, which writes all incoming messages to /data.
+ Introduced a LOG_LEVEL option for configurable logging.

## v1.4
Thanks to @justinh998 for adding two-way message forwarding to Growatt Cloud! 🎉

You can enable the relay by setting:
--env ACTIVATE_COMMUNICATION_GROWATT_SERVER=True

Note: Once enabled, your device can be controlled by Growatt. This can be seen as both a benefit and a potential risk, depending on your use case.

## v1.3
Use REGISTER_FILTER variable to set the right mapping for your Inverters and batteries.

Example: --env REGISTER_FILTER=QMN000XXXXXXXX:NEO800,YYYYYYYYXXXXX:NOAH

## v1.2
Good news, everyone!

In this release, NOAH-series batteries are now partially (mapping isn't complete yet) supported and will show up in Home Assistant as—yep, you guessed it—battery.

The updated register mapping results in a large number of new sensors appearing in Home Assistant. This will be addressed in the upcoming release through device-based register masks.

## v1.1
Added support for config messages and enhanced device information

## v1.0
Another try
