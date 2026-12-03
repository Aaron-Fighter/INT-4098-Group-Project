# StepMate AIM

**A robot for guided delivery, task sequencing, and physical rewards.**

StepMate AIM is the interactive learning prototype developed for the INT 4098 Group Project. A learner presents a blue barrel, arranges AprilTag signs, and taps the robot's screen to begin. The VEX AIM robot collects the barrel, follows the signs, and delivers it to a receiving area. A Windows dashboard combines robot vision and status reports with an infrared sensor to confirm deliveries and award points. When the chosen goal is reached, a NodeMCU-controlled servo opens the reward gate.

The interaction uses short spoken instructions, visible direction prompts, and a consistent listen-then-act sequence. The learner receives feedback at each stage, from finding the barrel to completing a delivery.

## What the product does

- Guides the task with eight spoken messages and three direction images.
- Waits for each spoken message to finish before advancing to its associated action.
- Uses AprilTag IDs 1 and 2 for left turns, 3 and 4 for right turns, and 0 for unloading.
- Searches for a missing route sign using small turns while displaying the built-in sunglasses face.
- Performs the built-in happy behavior after confirmed unloading and the final voice message. An unsuccessful sign search ends with the built-in silly behavior.
- Shows connection status, delivery progress, points, and an optional live camera preview on the desktop dashboard.
- Opens a physical reward gate when the dashboard's point goal is reached.

The happy behavior marks **robot-confirmed unloading**. The dashboard separately checks the receiving area and robot evidence before awarding a point; the happy behavior itself is not a scoring signal. The desktop window currently retains the title **Smart Routine Assistant**.

## System overview

Three programs run on three devices:

- **VEX AIM:** `vex_aim/INT4098.aimpython` controls collection, navigation, unloading, speech, and expressive feedback.
- **Windows computer:** `desktop_app/routine_app_v3_3_trial.py` receives AIM data over Wi-Fi and NodeMCU readings over USB, then manages scoring and rewards.
- **NodeMCU:** `firmware/receiving_zone_ir/receiving_zone_ir.ino` reads the infrared sensor and operates the reward servo.

```text
VEX AIM robot <-- Wi-Fi --> Windows dashboard <-- USB serial --> NodeMCU
                                                                  |
                                                       Infrared sensor + servo
```

The AIM transport program runs on the robot. Starting or closing the desktop dashboard does not start or stop that onboard program. Use AIM's touchscreen or its own Stop control to stop transport.

## Repository layout

The project root is the folder containing this `README.md`. Repository paths such as `vex_aim/INT4098.aimpython` start there, so you can save or extract the project wherever you like.

```text
.
  README.md
  start_dashboard.bat
  COPY_MANIFEST.json
  desktop_app/
    routine_app_v3_3_trial.py
    environment.yml
    requirements.txt
    setup.py
    dashboard_settings.example.json
    vex/
  vex_aim/
    INT4098.aimpython
    images/
      forward.png
      left.png
      right.png
    sounds/
      sound1.mp3 ... sound8.mp3
      voice_manifest.json
  firmware/
    receiving_zone_ir/
      receiving_zone_ir.ino
```

The programs and assets needed for this build are included. Installers, virtual environments, historical versions, and the mechanical parts for the reward box are not included. `COPY_MANIFEST.json` records the origin of the organized copy and its source-file checksums; it is not needed to run the product.

## Before you begin

### Hardware

- A charged VEX AIM robot and its blue barrel.
- AprilTag signs with IDs 0 through 4, as required by your route.
- A NodeMCU 1.0 board using the ESP-12E/ESP8266 module.
- An infrared obstacle-detection module with an active-LOW digital output. The reference build uses a module labeled Infrared Obstacle Avoidance V2.0 with V, G, L, and D pins.
- An SG90 servo, or a compatible servo, mounted to a reward gate.
- A suitable external servo power supply, jumper wires, and a common ground.
- A Windows x64 computer with Wi-Fi and USB data connections for setup and the NodeMCU.

### Software

Install these tools before connecting the computer to the robot's access point:

- [Miniconda](https://www.anaconda.com/docs/getting-started/installation), or an existing Conda installation.
- VEXcode AIM for opening and downloading the robot project and uploading assets.
- [Arduino IDE](https://www.arduino.cc/en/software) with the ESP8266 board package.
- VS Code with the Python extension, if you want to edit or run the desktop program there.

The supplied Conda snapshot targets Windows and Python 3.14.3. The firmware was prepared for ESP8266 Arduino core 3.1.2. Its desktop dependencies are `websocket-client`, `pyserial`, `Pillow`, and the bundled `vex` library.

## 1. Set up the Conda environment

Open **Miniconda Prompt** from the Windows Start menu, or use a **Command Prompt (CMD)** terminal with Conda available. In File Explorer, find the folder containing this `README.md`, then open its `desktop_app` subfolder. You should see `environment.yml` there. Copy the folder path from the address bar and use it in place of `<DESKTOP_APP_FOLDER>` below. Keep the quotes so the command works with spaces in the path.

```bat
cd /d "<DESKTOP_APP_FOLDER>"
conda env create -f environment.yml
conda activate aim-trial
python -m pip install -r requirements.txt
```

Run `conda env create` only when `aim-trial` does not already exist. If you already configured that environment, activate it and run the dependency-install command from `desktop_app`.

The requirements file includes `-e .`, which installs this directory's VEX library in editable mode. Run it from `desktop_app`, where `setup.py` is located. After moving the checkout, run `python -m pip install -e .` there again to update the editable installation path.

If CMD does not recognize `conda`, use **Miniconda Prompt**. To stay in CMD, locate your Miniconda installation folder in File Explorer and check that it contains `Scripts\activate.bat`. Replace `<MINICONDA_FOLDER>` with that installation folder's path, keep the quotes, then run the setup commands above.

```bat
call "<MINICONDA_FOLDER>\Scripts\activate.bat"
```

Check the selected Python executable and required imports:

```bat
python -c "import sys; print(sys.executable)"
python -c "import tkinter, serial, websocket, PIL, vex; print('Dependencies available')"
```

In VS Code, open **Python: Select Interpreter** from the Command Palette and select the executable printed above. The terminal prompt should show `(aim-trial)`.

See the [Conda environment guide](https://docs.conda.io/projects/conda/en/stable/user-guide/tasks/manage-environments.html) for environment-management details.

## 2. Wire and program the NodeMCU

### Connect the receiving-area sensor and reward servo

With power disconnected, connect:

- Infrared **D** to NodeMCU **D5 / GPIO14**.
- Infrared **G** to **GND**.
- Infrared **V** to a supply supported by the actual module. Use NodeMCU 3V3 only if the module is rated to operate at 3.3 V.
- Infrared **L** is unused in this project.
- Servo signal to NodeMCU **D4**.
- Servo power to its rated external supply, with the supply ground, servo ground, and NodeMCU GND connected together.

The sensor's D output must be safe for the ESP8266's 3.3 V GPIO. A module powered from 5 V needs a verified compatible output or appropriate level conversion before connection to D5. Do not power the servo from the NodeMCU 3V3 pin. Check the actual servo rating; TowerPro specifies 4.8 V for its analog SG90 and external power. See the [ESP8266 electrical specifications](https://documentation.espressif.com/0a-esp8266ex_datasheet_en.pdf) and [SG90 specifications](https://towerpro.com.tw/product/sg90-analog/).

Mount the infrared sensor so a delivered barrel blocks its detection area. Mount the servo arm so the programmed closed and open positions match the reward gate.

### Install board support and upload

1. Open Arduino IDE and its **Preferences**.
2. Add this address under **Additional Boards Manager URLs**:

   ```text
   https://arduino.esp8266.com/stable/package_esp8266com_index.json
   ```

3. Open **Boards Manager**, find **esp8266 by ESP8266 Community**, and install version **3.1.2** to match this build.
4. Select **NodeMCU 1.0 (ESP-12E Module)** as the board.
5. Connect the NodeMCU with a USB data cable and select its actual COM port. The reference computer uses **COM5**.
6. Open [receiving_zone_ir.ino](firmware/receiving_zone_ir/receiving_zone_ir.ino) and upload it. Keep the sketch inside its matching `receiving_zone_ir` folder.
7. Open Serial Monitor at **115200 baud**. With the area clear, expect `ZONE CLEAR` after about 0.6 seconds. With an object detected, expect `ZONE OCCUPIED` after about 1.5 seconds. `ZONE UNKNOWN` is normal briefly during startup.
8. Close Serial Monitor before starting the desktop dashboard, so the dashboard can open the same port.

The input is **LOW when an object is detected** and **HIGH when clear**. It provides a presence signal, not a distance measurement. The dashboard's distance-calibration control is therefore unavailable in this mode.

Board-package installation is documented in the [official ESP8266 Arduino instructions](https://github.com/esp8266/Arduino/blob/master/doc/installing.rst).

## 3. Upload the AIM images and audio

Connect the AIM robot to VEXcode AIM, using a USB data cable for this initial setup. Stop any running robot project before replacing its assets.

### Direction images

1. Open the **Control Panel** using the gear icon.
2. Select **Images**, then **Load Images** if shown.
3. Use the upload icon for each required slot, choose **Upload Custom Image**, and select the corresponding file:

   - **IMAGE1:** [forward.png](vex_aim/images/forward.png)
   - **IMAGE2:** [left.png](vex_aim/images/left.png)
   - **IMAGE3:** [right.png](vex_aim/images/right.png)

4. Confirm that the three slots contain the correct arrows.

These are display images for the robot screen. Navigation uses the printed AprilTag signs, not these PNGs. The supplied PNGs are 240 x 240 pixels with matching colors and arrow styles. See [VEX's image-upload guide](https://kb.vex.com/hc/en-us/articles/34982897696020-Uploading-Custom-Images-in-VEXcode-AIM).

### Spoken instructions

Open **Control Panel > Sounds**. For each slot, select its upload icon, choose **Upload Custom Sound**, then **Select File**. Upload the supplied files to these exact slots:

- **SOUND1:** [sound1.mp3](vex_aim/sounds/sound1.mp3) - "Please show me the blue barrel." (1.542 s)
- **SOUND2:** [sound2.mp3](vex_aim/sounds/sound2.mp3) - "Blue barrel found!" (1.228 s)
- **SOUND3:** [sound3.mp3](vex_aim/sounds/sound3.mp3) - "Place your tags, then tap my screen to start." (2.848 s)
- **SOUND4:** [sound4.mp3](vex_aim/sounds/sound4.mp3) - "Starting now. Watch me collect the blue barrel." (3.031 s)
- **SOUND5:** [sound5.mp3](vex_aim/sounds/sound5.mp3) - "Stopping. Then turning left." (2.195 s)
- **SOUND6:** [sound6.mp3](vex_aim/sounds/sound6.mp3) - "Stopping. Then turning right." (2.116 s)
- **SOUND7:** [sound7.mp3](vex_aim/sounds/sound7.mp3) - "Stopping. Then putting down the blue barrel." (2.978 s)
- **SOUND8:** [sound8.mp3](vex_aim/sounds/sound8.mp3) - "Blue barrel placed. Well done!" (2.143 s)

Preview each uploaded sound using the robot playback button. All supplied clips are below 50 KB and shorter than 10 seconds, within the limits stated in [VEX's sound-upload guide](https://kb.vex.com/hc/en-us/articles/34986956044308-Uploading-Custom-Sounds-in-VEXcode-AIM).

The program uses measured clip durations, a startup allowance, and continuous silence confirmation to prevent early transitions. If you replace a recording or change its speaking rate, update both `VOICE_DURATIONS_SECONDS` in the robot project and [voice_manifest.json](vex_aim/sounds/voice_manifest.json).

Files stored on the computer are not automatically uploaded to AIM. Images and sounds must be sent through VEXcode AIM; they are separate from the program download.

## 4. Download the AIM program

1. In VEXcode AIM, open [INT4098.aimpython](vex_aim/INT4098.aimpython).
2. Retain the supplied vision configuration and uploaded asset-slot assignments.
3. Choose a program slot and download the project to the connected robot.
4. Keep the robot stationary during its startup calibration.

The current program identifies itself as:

```text
PROGRAM: ROADS-5-AUDIO8-SEARCH-MACROS-20261202-AUDIO1
```

The `.aimpython` project runs on the robot through VEXcode AIM. The Conda environment runs the separate desktop `.py` application.

## 5. Connect the computer to AIM Wi-Fi

1. On the robot, open **Settings > Radio > Access Point** and enable it.
2. Open the access-point information to see its SSID, password, and IP address.
3. Connect the computer to that Wi-Fi network using the displayed password.
4. Keep the NodeMCU connected to the computer over USB.

The default AIM access-point address is `192.168.4.1`. This project reads the host from [desktop_app/vex/settings.json](desktop_app/vex/settings.json). If you deliberately use a different robot IP, update its `connection.host` value to match.

A direct connection to the robot's access point can leave the computer without internet access, so complete software installation first. See [VEX's access-point setup guide](https://api.vex.com/aim/home/websocket/wifi_setup/connection_initial.html).

## 6. Start and configure the dashboard

If your `aim-trial` terminal is still open in `desktop_app` from step 1, run `python -u routine_app_v3_3_trial.py` there. In a new Miniconda Prompt or Conda-enabled CMD terminal, use the same `desktop_app` folder path from step 1 in place of `<DESKTOP_APP_FOLDER>`.

```bat
conda activate aim-trial
cd /d "<DESKTOP_APP_FOLDER>"
python -u routine_app_v3_3_trial.py
```

Alternatively, double-click [start_dashboard.bat](start_dashboard.bat) in the project root. It uses `conda run -n aim-trial` and changes to the correct application directory. If the launcher cannot locate Conda, use Miniconda Prompt and the commands above.

In **Smart Routine Assistant**:

1. Select the NodeMCU's actual port under **NodeMCU port**. Use **Refresh ports** if needed.
2. Set **Reward goal** to **1** for the first complete test, then select **Save settings**.
3. Enable **Show AIM camera** if you want the live preview.
4. Confirm the NodeMCU connection, incoming sensor readings, and AIM Wi-Fi status.
5. Leave the receiving area empty until the dashboard reports **Area clear**.

Local selections are saved in `desktop_app/dashboard_settings.json`, which is ignored by Git. A fresh checkout can use [dashboard_settings.example.json](desktop_app/dashboard_settings.example.json) as a reference and save its own settings through the interface.

## 7. Run a delivery and test the reward

Start with a simple route ending at Tag 0. Add turns after the complete pickup, delivery, and reward sequence works.

1. Place the robot on a flat surface with room to move. Put Tag 0 near the receiving area, facing the approaching robot, and align the sensor with where the barrel should be delivered.
2. Run the downloaded AIM program. Keep the robot still during calibration.
3. Wait for the request to show the blue barrel, then present it to the camera.
4. Listen to the identification and setup messages. Arrange the route signs, then tap and release the screen when prompted to start.
5. The robot finishes its starting message, collects the barrel, and follows the visible route signs.
6. At each turn, it stops, finishes its spoken turn instruction, and then turns. It processes the next sign after the current turn is complete.
7. At Tag 0, it finishes the unloading message, releases the barrel with **SOFT** force, and backs away.
8. After confirming release, it plays the final voice message and performs the happy behavior.
9. Check that the dashboard records one point. With the test goal set to 1, the NodeMCU should open and close the reward gate. Its serial receipts include `Reward started`, `Reward opened`, and `Reward closed`.

For a longer route:

- Use Tag **1** or **2** for a 90-degree left turn.
- Use Tag **3** or **4** for a 90-degree right turn.
- Finish with Tag **0** for unloading.
- Do not reuse the same ID within one run; handled IDs are ignored until the robot program is restarted.
- Keep each sign fully visible and within a usable camera distance. The small-angle search cannot recover a sign that is too close to fit in view or too far away to decode.

For several deliveries, keep the dashboard running, remove the delivered barrel, and wait for **Area clear** before running the robot program again. Points accumulate in that desktop session. **New session** resets the recorded points; it does not restart the robot program.

### What counts as a successful delivery

The dashboard must first see a clear receiving area and then an occupied one. It also requires fresh AIM evidence of a carried barrel, release, and unloading or retreat, with the robot stationary for confirmation. Infrared detection by itself does not award a point. Each accepted delivery contributes one point, and reaching the configured goal requests a reward.

### What happens when a sign is lost

The robot stops and waits about 0.5 seconds, then searches at target offsets of -10, +10, -20, +20, and 0 degrees relative to its search-start heading. It uses the sunglasses expression during the scan. Search is limited to about 10 seconds, with up to 2 additional seconds for returning to the original heading if no target is found.

A confirmed target resumes transport. A completed, unsuccessful search runs the silly behavior and ends the program. That behavior includes a full 360-degree turn. Touch-stop, cargo loss, or a search-motion fault stops the task directly instead.

## Troubleshooting

- **`conda` is not recognized:** open Miniconda Prompt or follow the activation instructions in [step 1](#1-set-up-the-conda-environment).
- **`pip install -e .` cannot find a Python project:** change to `desktop_app`, which contains `setup.py`.
- **NodeMCU USB is unavailable:** close Arduino Serial Monitor and other programs using the same port, check the USB data cable, and refresh the port list.
- **`ZONE UNKNOWN` persists:** check that the uploaded sketch is the `receiving_zone_ir` version, then check wiring, supply compatibility, and stable sensor output.
- **The sensor stays occupied:** clear the receiving area and adjust the module's detection range. The IR version does not use distance calibration.
- **AIM Wi-Fi status or camera is unavailable:** check the computer's Wi-Fi connection and the host in `desktop_app/vex/settings.json`.
- **Arrows or speech are missing or incorrect:** check the exact IMAGE1-3 and SOUND1-8 assignments, preview the robot's sounds, and download the current project again.
- **`AUDIO NO START`, `AUDIO BUSY`, or `AUDIO TIMEOUT`:** verify the uploaded audio and duration configuration. Playback errors stop progression rather than skip to the next action.
- **`NO ROUTE TAG`:** check tag ID, facing direction, lighting, distance, and whether that ID has already been handled in this run.
- **The happy behavior runs but no point appears:** inspect the dashboard's delivery-stage message, clear-to-occupied sensor transition, and fresh robot data. The robot's local celebration and desktop scoring are separate checks.

## Implementation guides

- [Firmware overview](firmware/README.md)
- [Infrared detection, wiring, and servo protocol](firmware/receiving_zone_ir/README.md)
- [VEX AIM program logic](vex_aim/README.md)
- [Direction-image configuration](vex_aim/images/README.md)
- [Speech slots and synchronization](vex_aim/sounds/README.md)

The bundled VEX WebSocket library's upstream introduction is preserved in [README_UPSTREAM.md](desktop_app/README_UPSTREAM.md).
