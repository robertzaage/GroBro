## v3.6.3
### Bug Fixes
+ The `Inverter Power` switch of a NEO no longer drops to off while the inverter runs. Its datalogger sometimes reports the last written setting, such as the output power limit, in place of the on/off state. GroBro now ignores values other than on and off
+ The add-on maps its config folder as `app_config`, so the Supervisor no longer warns about the legacy `addon_config`. This needs Supervisor 2026.07.1 or newer

## v3.6.2
### Bug Fixes
+ When a device doesn't answer the first setting of the hourly read, e.g. a NEO right after sunset, GroBro skips the rest instead of logging a warning for each one

## v3.6.1
### Bug Fixes
+ GroBro waits for its brokers when they aren't reachable at startup, e.g. while they restart, instead of stopping
+ A device counts as off 15 minutes after its last data, so a NEO no longer logs warnings after sunset

## v3.6.0
### New Features
+ Inverters behind a ShineWiLan-X2 show the values of their meter: voltage, current and power per phase, frequency and the import and export totals (#281)

### Bug Fixes
+ Settings are no longer read every hour from devices that are off, like a NEO at night, which only logged warnings

## v3.5.0
### New Features
+ A MID or MOD behind a ShineWiLan-X2 is recognized by its inverter serial, and MOD and MID get the battery and status values of the MIN TL-XH. Battery voltages of a MID were 10 times too small (#281)
+ The support bundle also contains messages GroBro doesn't decode yet, with all text in them masked (#281)

## v3.4.1
### New Features
+ The configuration guide shows step by step with screenshots how to point a NEO, NOAH or NEXA to GroBro in the ShinePhone app (#277)

### Bug Fixes
+ MIN, MOD and NEO show `Total work time` in hours and the start delay in seconds instead of unreadable text (#281)
+ No more error every 5 minutes for a short message some ShineWiLan-X2 dataloggers send (#281)
+ The NEXA gets meter readings the way a datalogger with a paired meter sends them, so it keeps the meter connected (#258)
+ The SPF `Float Charge Voltage` and `Bulk Charge Voltage` take 48.0–58.4 V like the manual, an SPF 6000 ES PLUS runs at 56.5 V float (#241)
+ The SPF sensors for the battery feed limits and the second output voltage are removed again, an SPF 6000 ES PLUS leaves these registers empty. Delete the leftover entities (#241)

## v3.4.0
### New Features
+ Built-in device broker: with `DEVICE_BROKER=builtin` GroBro opens the TLS port for your devices itself, no Mosquitto or EMQX setup for them. It accepts the dataloggers Mosquitto drops, creates a self-signed certificate for devices set to an IP address, and the `Devices` sensor shows which devices are connected. The default stays `external`
+ The add-on finds the MQTT broker of Home Assistant by itself: leave `TARGET_MQTT_HOST` empty and GroBro uses it with a login from Home Assistant. Existing settings keep working

## v3.3.0
### New Features
+ `READ_ALL_INTERVAL` is `60` by default: GroBro reads the settings of every device shortly after its first data and then every hour, so controls no longer stay `unknown`. `0` turns it off
+ An `Auto Time Sync` switch on every device overrides `AUTO_TIME_SYNC` and is kept across restarts. The sync at 00:00 and 12:00 skips sleeping devices, they get the time when they wake up
+ A `Debug Logging` switch on the GroBro device turns on debug logging without a restart
+ Readable fault and warning texts for TL-X, TL-XH and MOD inverters in the `Status` sensor and the `Fault` event, from the Growatt manuals
+ New experimental SPF controls for the bulk and float charge voltage, and sensors for the low DC cut-off voltage and the battery feed limits
+ New experimental `Battery 1 Fault` to `Battery 4 Fault` sensors for NEXA
+ The support bundle also contains the datalogger firmware, when settings were last read and the clock last set, the certificate check, the time zone and, with `GROWATT_CLOUD`, what the cloud sent to the devices (#194)

### Bug Fixes
+ The SPF battery limits use the right scale, they showed ten times the value and wrote a tenth of it. The SoC limits only apply to lithium batteries now, other types get them in volts, a new `Battery Type` sensor shows which (#241)
+ `Read All Values` sends one read per second and a write is read back after 3 seconds. SPF dataloggers handle one request at a time and missed most of them (#241)
+ The SPF `Battery charge energy today/total` sensors are hidden by default, an SPF 6000 ES PLUS sends other values there (#241)
+ The battery values of MIN TL-XH and TL-XH2 inverters were read from the wrong registers, they follow the Growatt protocol now. New diagnostic sensors show the highest and lowest cell voltage
+ The `Power factor` of NEO, MOD and TL-XH inverters gets its settings from 3.2.0, Home Assistant rejected them because of an empty icon
+ NEXA time slots that run every day show all weekdays on, and turning off the last day is refused, the NEXA would run the slot every day
+ GroBro passes at most one smart meter reading every 5 seconds to a NOAH or NEXA, faster readings piled up in the NEXA (#258)
+ The migration stubs of the old discovery go out once per device and connection instead of with every message
+ `Wi-Fi Signal Strength` and `Update Interval` are numbers, e.g. `-64` instead of `-064`
+ Serials inside messages are cleaned of stray bytes, so they can't end up in topics and file names (ShineWeLink)
+ Log messages are uniform and name the device. A refused broker login shows as a warning, and config values like broker hostnames stay out of the support bundle

## v3.2.0

### New Features
+ Blueprints for zero export, smart meter readings and fault notifications, and dashboard examples for balcony batteries and inverters
+ A `Fault` event entity for inverters and SPF devices, for automations that react to faults, warnings and cleared faults
+ The container image has a health check
+ NEXA: `Battery 1–4 Serial` sensors show which pack sits in which slot (#257)
+ `KEEP_BATTERY_POSITION` now keeps every NOAH or NEXA battery pack in its slot by its serial, instead of only logging a warning when the device renumbers the packs. Their entities and history stay with the physical pack. This is experimental (#196, #257)
+ NEXA: a hidden `Stacked NOAH PV Power` sensor shows the PV of stacked NOAHs, which the NEXA only reports as part of its total. This is experimental (#243)
+ NOAH: a `Smart Meter Power` sensor shows the grid power the NOAH reads from its smart meter, positive for import and negative for export (#255)
+ New [register maps](https://robertzaage.github.io/GroBro/registers/) site listing every value and control per device
+ Simpler setup without a domain or open port: devices set to the IP address of the broker accept any certificate, so the configuration guide now uses a self-signed one
+ The certificate guide is updated after tests on a NEO: with a hostname a certificate from a public CA is needed, but adding the root certificate is not

### Bug Fixes
+ The support bundle no longer masks a firmware version such as `4.0.2.6` as an IP address
+ The daily energy of a NEO without cloud now resets every day: with `AUTO_TIME_SYNC`, GroBro sets the clock of a device as soon as it sends again after a pause, e.g. in the morning (#87)
+ The `Broker Certificate` sensor no longer warns about a missing root certificate, the devices have it built in. It warns about a self-signed certificate instead, and not at all when all devices use the IP address of the broker, they don't check the certificate then
+ The datalogger settings (update interval, MQTT host and port, system time) show their values as soon as a device connects, instead of `unknown` until `Read All Values`
+ Fixed the `Power factor` of NEO, TL-XH and MOD inverters showing values like 19967 instead of 0.9967
+ Fixed the log filling up with `Parsing GrowattModbusBlock` and `'NoneType' object has no attribute 'size'` warnings for messages GroBro can't read
+ The `Smart Meter Power` of NOAH and NEXA shows `unknown` without a smart meter instead of -30000 W
+ NEXA and other devices confirm a written setting, the control now shows the confirmed value right away instead of logging the confirmation as unknown message (#259)

## v3.1.0

### Breaking Changes
+ The add-on now only runs on 64-bit systems (`aarch64`, `amd64`), like Home Assistant itself. The container image still supports 32-bit ARM

### New Features
+ New GroBro logo and a GroBro device in Home Assistant that shows the version, the broker connection and certificate, the devices GroBro sees and decoding errors
+ `Create Support Bundle` on the GroBro device writes an anonymized file with the last messages, values and log lines of your devices, ready to attach to an issue
+ NOAH and NEXA can use any meter for their `Smart Mode`, through the new `Smart Meter Reading` control or straight from MQTT with `METER_TOPIC`. This is experimental
+ `READ_ALL_INTERVAL` reads all settings periodically, so your controls always show the current values
+ The `Status` sensor shows readable fault and warning texts for SPH, SPA and SPF devices
+ New values: backup output (EPS) of SPH and SPA, battery alarms, battery faults and smart plug of the NEXA, and the inverter serial of devices behind a datalogger
+ New experimental controls: SPF priorities, charge currents, buzzer and battery SoC limits, and weekday switches for NEXA time slots (#241)
+ Tidier device pages: clear entity names, the precision the device reports (`230.1 V`) and technical values hidden for new installs
+ The add-on installs and updates from a prebuilt image instead of building on your Home Assistant. Container installs can opt in to an update entity with `UPDATE_CHECK`
+ New guide for the Energy dashboard and smart meter readings, and the supported devices list shows what's confirmed and what's experimental

### Bug Fixes
+ Devices behind a ShineWiFi-X or another generic datalogger are no longer recreated in Home Assistant after a GroBro restart, and `KEEP_LAST_VALUES` no longer restores old power values for them
+ NOAH and NEXA devices are no longer recreated in Home Assistant when a message doesn't report the battery count
+ Quick changes of time slot settings no longer overwrite each other
+ Devices become unavailable when GroBro stops, and instances with `MQTT_CLIENT_SUFFIX` no longer affect each other
+ An invalid command or a time slot with an unknown value no longer stops the connection to Home Assistant
+ Fixed `GROWATT_CLOUD=True` (capitalized) not forwarding anything in the container image
+ Fixed wrong and outdated add-on option descriptions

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
