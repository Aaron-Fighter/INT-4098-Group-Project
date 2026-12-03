# StepMate AIM Troubleshooting

[Back to the project README](../../README.md#quick-start)

## Dashboard and Conda

- **CMD cannot find `conda`.** Open Miniconda Prompt. To stay in CMD, locate `Scripts\activate.bat` under your Miniconda installation and run `call "<MINICONDA_FOLDER>\Scripts\activate.bat"`, replacing the placeholder with your installation path. Then run `conda activate aim-trial`.
- **The launcher closes or cannot find Conda.** Use the [manual launch commands](../../README.md#4-connect-aim-and-start-the-dashboard) in Miniconda Prompt to see the full error.
- **pip cannot find an editable project.** Run `python -m pip install -r requirements.txt` from `desktop_app`, where `setup.py` is located. After moving the checkout, run `python -m pip install -e .` there to refresh the editable install.
- **Imports fail or VS Code uses the wrong Python.** Activate `aim-trial` and run the checks below. In VS Code, choose **Python: Select Interpreter** and select the printed executable.

```bat
python -c "import sys; print(sys.executable)"
python -c "import tkinter, serial, websocket, PIL, vex; print('Dependencies available')"
```

## Connections and receiving area

- **NodeMCU port is missing or busy.** Check the USB data cable and serial driver. Close Arduino Serial Monitor and any other program using the port, then select **Refresh ports** in the dashboard.
- **AIM status or camera is unavailable.** Confirm the PC is on AIM’s access-point Wi-Fi. The default address is `192.168.4.1`. If the robot displays a different address, update `connection.host` in [settings.json](../../desktop_app/vex/settings.json). For the live preview, enable **Show AIM camera**.
- **`ZONE UNKNOWN` persists or the zone stays occupied.** Confirm the uploaded sketch is `receiving_zone_ir`. Check the sensor wiring, supply and alignment. Test at **115200 baud** with the area empty for about 0.6 s and blocked for about 1.5 s. If the output stays occupied, clear the detection area and adjust the module’s sensitivity. The IR build uses binary presence, so distance calibration is unavailable. See the [firmware guide](../../firmware/receiving_zone_ir/README.md#integration-and-fault-isolation).

## Route signs and onboard feedback

- **`NO ROUTE TAG`.** Check the ID, lighting, sign orientation and camera distance. Keep the entire tag in view. If the ID was used earlier in the same run, restart the AIM program before reusing it.
- **Arrows or speech are missing or incorrect.** Check the [IMAGE1–3 mapping](../../vex_aim/images/README.md#required-slot-mapping) and [SOUND1–8 mapping](../../vex_aim/sounds/README.md#slot-mapping). Preview the sounds on AIM and confirm the current project is downloaded.
- **`AUDIO NO START`, `AUDIO BUSY` or `AUDIO TIMEOUT`.** Check the uploaded clips and [playback timing settings](../../vex_aim/sounds/README.md#synchronization-configuration). Update the duration settings when replacing a recording.

## Scoring and the reward gate

- **AIM celebrates, but the score stays the same.** Check the dashboard’s delivery stage. The dashboard requires a clear-to-occupied sensor transition and fresh robot evidence of unloading before awarding a point. Clear the receiving area and wait for **Area clear** before restarting the AIM program for the next delivery.
- **The score reaches the goal, but the gate does not move.** Check that the correct goal is saved and the NodeMCU is connected. Check the [servo supply, ground and linkage](../../firmware/receiving_zone_ir/README.md#servo-and-reward-gate). The firmware reports `Reward started`, `Reward opened` and `Reward closed` for an accepted cycle.
