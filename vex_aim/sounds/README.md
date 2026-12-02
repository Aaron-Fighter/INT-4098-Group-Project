# Spoken Instructions and Playback Timing

Upload each supplied MP3 to its matching SOUND slot in VEXcode AIM. The project constants refer to robot-local `sound1.mp3` through `sound8.mp3`; files on the computer are not automatically transferred.

## Slot mapping

- **SOUND1:** [sound1.mp3](sound1.mp3) - Please show me the blue barrel. **1.542 s**
- **SOUND2:** [sound2.mp3](sound2.mp3) - Blue barrel found! **1.228 s**
- **SOUND3:** [sound3.mp3](sound3.mp3) - Place your tags, then tap my screen to start. **2.848 s**
- **SOUND4:** [sound4.mp3](sound4.mp3) - Starting now. Watch me collect the blue barrel. **3.031 s**
- **SOUND5:** [sound5.mp3](sound5.mp3) - Stopping. Then turning left. **2.195 s**
- **SOUND6:** [sound6.mp3](sound6.mp3) - Stopping. Then turning right. **2.116 s**
- **SOUND7:** [sound7.mp3](sound7.mp3) - Stopping. Then putting down the blue barrel. **2.978 s**
- **SOUND8:** [sound8.mp3](sound8.mp3) - Blue barrel placed. Well done! **2.143 s**

Durations are sums of MPEG audio-frame durations, rounded upward to milliseconds, including encoder padding. [voice_manifest.json](voice_manifest.json) records the original names, file sizes, durations, and SHA256 hashes. The recordings were not edited during project organization.

## Upload and check

In **Control Panel > Sounds**, choose a slot's upload icon, **Upload Custom Sound**, then **Select File**. Send the corresponding MP3 and preview it using the robot playback control. Check the spoken sentence as well as the slot number.

All supplied files are below 50 KB and shorter than 10 seconds. See the [official AIM sound-upload instructions](https://kb.vex.com/hc/en-us/articles/34986956044308-Uploading-Custom-Sounds-in-VEXcode-AIM).

## Synchronization configuration

These settings are in [INT4098.aimpython](../INT4098.aimpython):

```python
VOICE_ACTION_SYNC = True
VOICE_DURATIONS_SECONDS = (1.542, 1.228, 2.848, 3.031, 2.195, 2.116, 2.978, 2.143)
AUDIO_START_MARGIN_SECONDS = 0.5
AUDIO_END_QUIET_SECONDS = 0.5
AUDIO_FINAL_QUIET_SECONDS = 0.8
AUDIO_IDLE_QUIET_SECONDS = 0.2
AUDIO_START_SECONDS = 2
AUDIO_TIMEOUT_SECONDS = 12
```

The normal playback path stops motion and waits for an idle channel, starts the file, requires activity, and then checks both a measured-duration guard and continuous inactivity. SOUND8 uses the longer final quiet period. A momentary False from `is_active()` cannot by itself release the next action.

The next voice is not allowed to overwrite the previous one. Observation callbacks may refresh vision, but stage transitions remain sequential. A missing start, busy channel, timeout, or touch-stop aborts playback rather than skipping an instruction.

SOUND3 is the setup exception for touch handling: an early touch does not skip its instructions or start transport. Afterward, the learner must release, press, and release the screen to begin.

## Replacing a voice

1. Keep the intended slot assignment and export a supported MP3.
2. Measure the new file's duration and update its entry in `voice_manifest.json`, including size and SHA256.
3. Update the matching element of `VOICE_DURATIONS_SECONDS` in the native robot project.
4. Upload the new file into the correct SOUND slot, then download the updated project.
5. Test that the whole sentence finishes before the next voice, motion, or macro starts.

Changing only the recording or only the duration configuration can undermine synchronization. Turning `VOICE_ACTION_SYNC` off removes the duration protection and is intended for diagnosis.

The happy and silly macros use built-in ACT_HAPPY and ACT_SILLY sounds; those do not require extra SOUND slots. Their coordinated motion is intentionally part of each macro, while the preceding spoken instruction must finish first.

See the [program guide](../README.md#speech-and-action-synchronization) for the full sequence and the [product README](../../README.md) for setup.
