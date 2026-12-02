# Direction Images

The robot uses three PNGs to show commanded motion. All are 240 x 240 pixels, with a black background and cyan arrows. Left and right are mirrored, bent arrows indicating turns.

## Required slot mapping

- **IMAGE1:** [forward.png](forward.png) - forward movement.
- **IMAGE2:** [left.png](left.png) - left turns or leftward heading alignment.
- **IMAGE3:** [right.png](right.png) - right turns or rightward heading alignment.

Use VEXcode AIM's **Control Panel > Images**. Select **Load Images** if shown, then use each slot's upload icon and **Upload Custom Image** to send the matching file. Confirm the slot numbers before running the robot.

These files are robot-screen prompts, not navigation signs. Navigation uses printed AprilTags. Saving a PNG on the computer does not upload it to the robot.

## Display behavior

`show_direction_image()` loads the matching on-robot file and prints a direction label. It avoids reloading the same arrow on every tracking poll. A stop restores the stage's text prompt.

During lost-sign search, `_feedback_searching` suppresses arrows so the CONFIDENT sunglasses expression remains visible. The expressive macros manage their own faces and lights.

If an image call raises an error, the program records `Direction image skipped` and falls back to text. A direction label remains useful when firmware silently fails to display a missing image. Every display update must preserve the reserved delivery cursor used by the dashboard.

The feature can be disabled with `ENABLE_DIRECTION_IMAGES = False`, followed by downloading the changed project. Keep important shapes near the image center so the circular screen does not crop them.

See the [robot program guide](../README.md) for stage logic and the [product setup guide](../../README.md#3-upload-the-aim-images-and-audio) for upload steps. VEX documents the interface in its [custom image guide](https://kb.vex.com/hc/en-us/articles/34982897696020-Uploading-Custom-Images-in-VEXcode-AIM).
