# Infrared Receiving Area and Reward Gate

This guide describes [receiving_zone_ir.ino](receiving_zone_ir.ino), the hardware controller for StepMate AIM. The reference target is **NodeMCU 1.0 (ESP-12E Module)** using ESP8266 Arduino core **3.1.2**. Serial communication uses **115200 baud**.

## Hardware connections

### Infrared sensor

The reference module has pins labeled V, G, L, and D. This firmware uses its digital presence output:

- **D -> D5 / GPIO14:** digital detection input, configured as `INPUT_PULLUP`.
- **G -> GND:** common ground with the NodeMCU.
- **V -> a supply supported by the module:** use NodeMCU 3V3 only if the module is rated to operate at 3.3 V.
- **L:** unused by this firmware; leave it unconnected in this build.

The D output must be compatible with the ESP8266's 3.3 V GPIO. If the module requires a 5 V supply, verify its output level and use suitable level conversion where needed before connecting D5. The firmware does not identify the module's supply requirements automatically.

### Servo and reward gate

- **Signal -> D4 / GPIO2.**
- **Power -> an external regulated supply matching the actual servo's rating.**
- **Servo ground -> supply ground and NodeMCU GND.**

Do not power the servo from NodeMCU 3V3. Mount the arm so the configured closed and open positions match the gate's travel. Servo wire colors vary; identify signal, supply, and ground from the actual part.

The program commands the closed position during startup. Check the mechanism before powering it, and avoid forcing the servo against a mechanical stop. Supply instability under servo load can restart the board.

D4 and D5 are board labels, not raw GPIO numbers. The mapping is defined by the [ESP8266 NodeMCU board variant](https://raw.githubusercontent.com/esp8266/Arduino/3.1.2/variants/nodemcu/pins_arduino.h). Electrical references are the [ESP8266 datasheet](https://documentation.espressif.com/0a-esp8266ex_datasheet_en.pdf) and the [manufacturer's SG90 specifications](https://towerpro.com.tw/product/sg90-analog/), which list 4.8 V for the analog SG90 and external power.

## Detection logic

The sensor is active LOW:

- **LOW:** the sensor reports an object in its detection area.
- **HIGH:** the sensor reports the area clear.

These are binary presence states, not distance readings or proof that the detected object is a blue barrel. Aim the sensor at the receiving area and adjust the module's sensitivity for the actual barrel, surface, and lighting.

`pollZone()` samples D5 at intervals of at least **75 ms**. A raw reading becomes a candidate state. If the reading changes, its candidate timer restarts. The confirmed state changes only when the candidate persists long enough:

- `OCCUPIED_DEBOUNCE_MS = 1500`: LOW must remain stable for at least 1.5 seconds.
- `CLEAR_DEBOUNCE_MS = 600`: HIGH must remain stable for at least 0.6 seconds.

Confirmation can take slightly longer because of sampling and loop scheduling. Repeated HIGH/LOW changes restart confirmation rather than immediately changing the reported zone.

At startup the confirmed state is `UNKNOWN`. It remains unknown until one candidate passes its threshold. After confirmation, short disturbances leave the previous confirmed state in place until the opposite reading passes its own threshold.

An unplugged input can read HIGH because of `INPUT_PULLUP`; this design does not independently detect a disconnected sensor. A responsive board and a clear reading do not prove the sensor wiring is intact.

## Serial status output

Status changes are reported immediately after confirmation. The same confirmed state is also reported approximately every **500 ms** as a heartbeat.

Startup identification:

```text
FIRMWARE receiving_zone_ir v1.1 D5 LOW_ACTIVE
```

Zone messages:

```text
ZONE UNKNOWN
ZONE CLEAR
ZONE OCCUPIED
```

Each report also includes a diagnostic line, for example:

```text
IR D5=LOW candidate=LOW held_ms=1575 uptime_ms=3150
ZONE OCCUPIED
```

- `D5` is the current raw electrical reading.
- `candidate` is the state currently being timed, or `UNKNOWN` before sampling.
- `held_ms` is the time the current candidate has persisted.
- `uptime_ms` is time since the board started.

Raw D5 can differ temporarily from the confirmed zone while a new reading is being debounced. Repeated startup banners and a resetting uptime indicate board restarts. Rapidly changing readings with a low `held_ms` indicate that the candidate is not remaining stable.

The desktop receiver uses the `ZONE` messages and ignores diagnostic lines. The firmware deliberately does not send `Distance:` reports, so the dashboard uses its digital-zone mode and disables distance calibration.

## Reward command protocol

Send the case-sensitive ASCII command followed by a newline:

```text
REWARD
```

Both `REWARD\n` and `REWARD\r\n` are accepted. Additional spaces, lowercase text, and other lines are not reward commands. Overlong lines are discarded until the next newline. The parser handles at most **32 serial bytes per loop**, allowing sensing and servo updates to continue.

The desktop currently sends a separate `!` line before `REWARD`. That line is ignored and terminates any partial command; it is not an additional actuator command.

A reward is accepted only while the gate state is `Idle`. Commands received during an active cycle are ignored, not queued. A new valid command after the cycle finishes can start another cycle; the firmware has no request-ID deduplication or point counter.

Sensor occupancy does not authorize the gate locally. The desktop application decides when a reward is due and sends the command.

## Servo state machine

`pollRewardGate()` uses elapsed time rather than blocking delays:

```text
Idle -> Opening -> Holding -> Closing -> Settling -> Idle
```

Current settings are:

- `GATE_CLOSED_DEG = 0`
- `GATE_OPEN_DEG = 180`
- `GATE_STEP_DEG = 3`
- `GATE_STEP_MS = 30`
- `GATE_OPEN_MS = 700`
- `GATE_CLOSE_SETTLE_MS = 150`

Opening and closing advance by up to 3 commanded degrees every 30 ms. A nominal full cycle takes about **4.45 seconds**, plus scheduling overhead. Sensor sampling and heartbeat reports continue during the cycle.

The controller emits these receipts:

1. `Reward started`: an idle controller accepted the command.
2. `Reward opened`: the commanded angle reached the open target.
3. `Reward closed`: the commanded angle returned to the closed target and the settling interval elapsed.

There is no gate-position feedback sensor. These messages describe the software sequence, not a measurement of the physical gate or confirmation that a reward was dispensed. The angle values are logical servo commands; actual travel depends on the servo and linkage.

## Upload and bench check

1. Follow the board-package setup in the [product README](../../README.md#2-wire-and-program-the-nodemcu).
2. Open the sketch inside its matching `receiving_zone_ir` directory.
3. Select **NodeMCU 1.0 (ESP-12E Module)** and the actual USB serial port. The reference computer uses COM5.
4. Close the desktop dashboard before uploading, then upload the sketch.
5. Open Serial Monitor at 115200 baud. Check the startup banner and clear-to-occupied transitions using the intervals above.
6. With the servo supply and mechanism ready, use a newline ending to send one `REWARD` command. Check the three receipts and actual gate motion.
7. Close Serial Monitor before the dashboard opens the port.

## Integration and fault isolation

The desktop awards one point when the NodeMCU reports `ZONE OCCUPIED` after `ZONE CLEAR` and AIM vision confirms blue barrel release. The next point requires a new clear state. The desktop requests a reward when the score reaches the goal.

- **Persistent UNKNOWN:** check stable raw input, wiring, supply compatibility, and module sensitivity.
- **Always occupied:** remove objects, inspect reflections and alignment, and adjust the module's threshold.
- **No serial port:** check the USB data cable and the board's USB serial driver.
- **Port busy:** close Serial Monitor or another process holding the same port.
- **Restarts during gate movement:** inspect the external servo supply, ground connections, and USB power stability.
- **Receipts without gate movement:** check servo power, D4 signal wiring, linkage, and the configured endpoints.
- **No reward despite occupancy:** check the prior clear state, the dashboard's vision status, and the score and goal.

For the complete run sequence, see [StepMate AIM](../../README.md). For the robot-side logic, see the [VEX AIM program guide](../../vex_aim/README.md).
