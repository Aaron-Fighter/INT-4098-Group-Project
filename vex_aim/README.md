# VEX AIM Program Logic

[INT4098.aimpython](INT4098.aimpython) is the onboard transport program for StepMate AIM. Open and download it with **VEXcode AIM**. It is a native project containing Python text and robot configuration; it is not the desktop Python entry point.

The desktop application receives AIM status and vision over Wi-Fi, with an optional camera preview. It combines AIM's visual evidence of barrel release with the NodeMCU's infrared readings to score deliveries and trigger rewards.

Current program identifier:

```text
ROADS-5-AUDIO8-SEARCH-MACROS-20261202-AUDIO1
```

## Main task sequence

```text
Calibrate -> Request blue barrel -> Confirm detection -> Request route setup
          -> Wait for touch -> Announce start -> Collect barrel
          -> Follow signs / recover lost sign -> Unload and retreat
          -> Confirm release -> Final voice -> Happy behavior
```

1. `main()` stops motion and audio, checks required vision/audio names, enables tag detection, and calibrates the inertial sensor.
2. `wait_for_blue()` plays SOUND1, then confirms a blue-barrel candidate and plays SOUND2. Vision can refresh during speech, but speech must finish before the stage advances.
3. `wait_for_start()` plays SOUND3 and waits for a release-press-release touch sequence, then plays SOUND4 before collection starts. Early touches during SOUND3 do not skip the setup message.
4. `collect_blue()` uses model and configured color observations to approach and check the barrel at the magnetic attachment. Near the barrel, the final approach is limited to 45 mm at 12% speed, with a 2.4-second limit and a stationary grip check.
5. `follow_road_signs()` selects and follows valid signs while monitoring cargo and route time.
6. `place_blue()` plays SOUND7, uses `robot.kicker.kick(SOFT)`, retreats, and confirms that the barrel is no longer held.
7. After SOUND8 finishes, `completion_feedback()` runs the happy behavior. The onboard task then ends.

The code can use the built-in barrel model and configured blue-color evidence. Keep the supplied generated vision configuration when editing the project.

## Route-sign selection and approach

`select_route_tag()` accepts existing AprilTag detections with IDs **0-4**, excludes IDs already handled in the current run, and requires an absolute camera bearing of at most **45 degrees**.

- IDs **1 and 2:** turn left 90 degrees.
- IDs **3 and 4:** turn right 90 degrees.
- ID **0:** unload and end transport.

Before a target is locked, the widest valid tag in the image is selected. Its ID must remain the candidate for about **0.3 seconds**. After locking, the program continues to seek that same ID; another visible tag does not replace it automatically.

A handled ID cannot be reused during the same run. Restart the robot program to clear the handled-ID list.

For a tag narrower than **60 pixels**, `follow()` commands forward motion at **15%** only when the absolute bearing is at most **15 degrees**. Otherwise it turns in place to align. Steering is `bearing * 0.8`, limited to a control magnitude of 15.

To trigger the sign's action, the robot stops when tag width is at least **60 pixels** and absolute bearing is at most **8 degrees**, then confirms those conditions for about **0.3 seconds**. A wide tag that is not aligned is approached by rotation rather than further forward movement.

The 60-pixel threshold is an action-trigger size, not a minimum decoding size or a fixed physical distance. Confirmation uses elapsed time and repeated observations; it does not independently verify new camera-frame IDs or require a fixed box position.

`turn_at_sign()` finishes the appropriate spoken instruction before commanding the turn. It waits for turn completion, applies an 8-second timeout, and checks that the absolute inertial rotation change is within 15 degrees of 90. The next route target is processed after this operation returns.

## Missing-sign recovery

A missing current target causes an immediate stop. If it remains missing for **0.5 seconds**, `search_route_tag()` begins a bounded scan:

- Show the built-in **CONFIDENT** sunglasses face; search takes priority over direction images.
- Record the starting inertial rotation as the reference heading.
- Search target offsets **-10, +10, -20, +20, 0 degrees** relative to that reference.
- Turn at **20 degrees/second** and dwell about **0.3 seconds** at each waypoint.
- Sample vision during movement. On a valid detection, stop and confirm the same candidate ID for about 0.3 seconds before resuming transport.
- Preserve a previously locked target ID. If no ID was locked, use the normal valid-ID and largest-width rules.

Search has a **10-second** budget, also bounded by the remaining route time. If no target is confirmed, return toward the reference heading with an independent **2-second** limit and a **2-degree** completion tolerance. Target offsets are limited to +/-20 degrees; measured drift beyond **23 degrees** raises `SEARCH HEADING`.

A completed unsuccessful search reports the stopped phase, runs the **silly** behavior, and ends the task. Touch-stop, lost cargo, excessive heading drift, and return timeout stop directly instead of adding that behavior.

Search only rotates the robot. It does not drive forward or backward. The later silly behavior is separate and includes a full 360-degree turn. A badly cropped or very distant tag can remain undecodable despite the scan.

Cargo loss persisting about **1 second** aborts route following or search. The route-following stage has a **120-second** overall limit.

## Unloading and release confirmation

At Tag 0 the program:

1. Stops and finishes SOUND7.
2. Pushes the barrel with SOFT force and reports `UNLOADING`.
3. Waits 0.5 seconds, then retreats **50 mm** at the normal 15% drive setting. Retreat has a 5-second timeout.
4. Checks `grip.sees_blue()` and requires the held-barrel indication to remain absent for about **0.3 seconds**, within a 3-second release-check window.
5. Reports `PLACED`, finishes SOUND8, and then runs the happy behavior.

The onboard release check determines when AIM reports `PLACED`. The desktop checks AIM vision for separation from the kicker and uses the receiving sensor to confirm occupancy.

If final speech or completion feedback fails after physical release, the code can retain the `PLACED` phase while showing a stop/error message. A local feedback failure does not itself reverse an already confirmed physical delivery.

## Speech and action synchronization

`VOICE_ACTION_SYNC = True` enables the default speech barrier in `play_voice()`:

- Stop movement and wait for the audio channel to be idle before starting a file.
- Reject reentrant voice requests using `_voice_in_progress`.
- Require observed audio activity, then use the measured file duration plus a **0.5-second** startup allowance as a minimum completion guard.
- Require continuous inactivity for at least **0.5 seconds**, or **0.8 seconds** for SOUND8. Silence confirmation starts no earlier than the expected clip end.
- Keep visual observation separate from stage transitions while the voice plays.
- Stop on a missing start, a busy channel, or playback timeout rather than advance to the next action.

The pre-play idle confirmation is **0.2 seconds**. The start timeout is **2 seconds**. The playback timeout is at least **12 seconds** and expands if a configured recording requires more time.

Turn instructions complete before turns begin, and the current turn completes before the next sign is processed. Macro audio starts after the final spoken instruction; the macro's own coordinated sound and movement remain part of that expressive sequence.

During normal transport and cancellable speech, a screen touch stops movement and audio. SOUND3 deliberately ignores early setup touches; the program subsequently requires a fresh start gesture.

See [audio configuration](sounds/README.md) before replacing any recording. Setting `VOICE_ACTION_SYNC` to False removes the duration-based protection and is intended for diagnosis, not normal operation.

## Direction images and expressive feedback

The three [direction images](images/README.md) are loaded from the robot's local IMAGE1-3 slots. They are shown when commanded forward motion or left/right alignment begins. Stops restore the existing text prompt. Repeated tracking polls do not reload an unchanged image.

Search uses CONFIDENT rather than an arrow. Completion and unsuccessful-search feedback use code adapted from the [official VEXcode AIM macros](https://api.vex.com/aim/home/python/Macro.html):

- `happy_macro_sequence()`: happy faces, built-in ACT_HAPPY audio, yellow/white lights, small heading changes, and short side-to-side movements.
- `silly_macro_sequence()`: built-in ACT_SILLY audio, changing faces and colors, and a full rotation.

Python macros are expanded command sequences, not a single `robot.act_happy()` method. This project uses nonblocking motion and short checked waits so touch-stop and timeouts remain effective. Optional feedback failures stop the macro, clean up motion/lights, and preserve useful text and delivery status.

These switches default to True:

```python
ENABLE_DIRECTION_IMAGES = True
ENABLE_SEARCH_EMOJI = True
ENABLE_EMOTION_MACROS = True
VOICE_ACTION_SYNC = True
```

## Delivery status sent to the dashboard

The dashboard reads a reserved screen cursor location from the read-only status stream. `DELIVERY_STATUS_ROW = 8`; the cursor column encodes:

- **2:** RUNNING
- **5:** UNLOADING
- **8:** PLACED
- **11:** STOPPED

`set_delivery_phase()` updates the phase, and `restore_delivery_cursor()` restores this marker after screen operations. Keep these calls when changing text, images, or expressions; an apparently harmless display edit can otherwise disrupt desktop delivery confirmation.

AIM's phase reports show delivery progress in the dashboard. The dashboard awards one point when the receiving sensor reports occupancy after a clear state and fresh AIM vision shows the blue barrel separated from the kicker. When the score reaches the goal, the dashboard sends a reward request to the NodeMCU.

## Compatibility and maintenance

- Use VEXcode AIM to edit/download the native project. Use Conda only for the separate desktop application.
- Preserve the generated configuration, IMAGE/SOUND constants, and reserved status marker.
- Tag lookup uses an ordinary loop because some AIM MicroPython builds do not support `next(iterator, default)`. See the [MicroPython builtins reference](https://docs.micropython.org/en/latest/library/builtins.html#next).
- Update the corresponding asset slot and duration metadata when changing media.
- Treat the drive percentages and search degrees/second as different units.
- Changing confirmation thresholds, debounce times, or pose tolerances can affect both navigation and scoring; check the full delivery sequence afterward.

For installation, uploads, and the first full product run, use the [root reproduction guide](../README.md). For infrared and servo behavior, see the [hardware firmware guide](../firmware/receiving_zone_ir/README.md).
