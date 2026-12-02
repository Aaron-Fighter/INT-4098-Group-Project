# INT 4098 Group Project

这是当前正式运行程序的整理副本。所有目录和文件使用英文名称；原目录和原文件保留在上一级位置。

## Project structure

```text
INT 4098 Group Project/
  README.md
  COPY_MANIFEST.json
  start_dashboard.bat
  desktop_app/
    routine_app_v3_3_trial.py
    environment.yml
    requirements.txt
    setup.py
    MANIFEST.in
    LICENSE
    README_UPSTREAM.md
    dashboard_settings.example.json
    dashboard_settings.json          # Local settings, ignored by Git
    vex/
  vex_aim/
    INT4098.aimpython
    images/
      forward.png
      left.png
      right.png
      README.txt
    sounds/
      sound1.mp3 ... sound8.mp3
      voice_manifest.json
      README.txt
  firmware/
    receiving_zone_ir/
      receiving_zone_ir.ino
      README.txt
```

电脑端试验版、机器人程序和红外线固件均从当前工作版本原样复制。图片与音频内容保持一致；8 个音频的本地文件名统一为 `sound1.mp3`～`sound8.mp3`，音频清单保留原始名称与 SHA256。

安装包、压缩包、旧程序、蓝牙验证、测试、日志、虚拟环境和历史备份继续留在原位置。`COPY_MANIFEST.json` 记录来源、校验值和新副本中调整过的配置，便于核对。

## Run the desktop dashboard

已经配置好 `aim-trial` 的电脑，可以双击根目录的 `start_dashboard.bat`。脚本会使用 Conda 运行 `desktop_app/routine_app_v3_3_trial.py`，不依赖旧的 `.venv`。

也可以在 VS Code 的 CMD 终端运行：

```bat
call "D:\miniconda\Scripts\activate.bat"
conda activate aim-trial
cd /d "D:\Learning Resource\group project\INT 4098 Group Project\desktop_app"
python -u routine_app_v3_3_trial.py
```

启动前关闭 Arduino 串口监视器，释放 NodeMCU 串口。当前设备使用 COM5；实际端口以本机为准。电脑连接 AIM 的 Wi-Fi 后，在界面确认 NodeMCU、AIM 状态与摄像头画面。

本地已复制当前的 `dashboard_settings.json`，可以继续使用已保存设置。该文件不会提交到 Git；交接时可参考 `dashboard_settings.example.json`，并在界面重新选择实际端口和目标分数。

## Recreate the Python environment

以下命令用于尚未创建 `aim-trial` 的新电脑。先切换到 `desktop_app` 目录，再执行：

```bat
conda env create -f environment.yml
conda activate aim-trial
python -m pip install -r requirements.txt
```

`environment.yml` 保留原环境的 Windows/Conda 版本记录，移除了旧电脑的绝对安装路径，以及应从本地源码安装的 `vex` 条目。`requirements.txt` 包含当前界面实际使用的依赖，并通过 `-e .` 安装同目录的 VEX 库。

已有环境且项目可以运行时，直接启动即可。移动过整个项目、或需要重新登记本地库路径时，在 `desktop_app` 中运行：

```bat
python -m pip install -e .
```

新副本的 `setup.py` 已修正包发现规则，并包含 `vex/settings.json`，便于正常安装这个本地库。

## Download the VEX AIM program

在 VEXcode AIM 中打开 `vex_aim/INT4098.aimpython`，下载到机器人。

方向图片对应：

- IMAGE1: `vex_aim/images/forward.png`
- IMAGE2: `vex_aim/images/left.png`
- IMAGE3: `vex_aim/images/right.png`

语音按编号对应：SOUND1 上传 `vex_aim/sounds/sound1.mp3`，依次到 SOUND8 上传 `sound8.mp3`。电脑上保存文件并不代表已经上传到机器人；机器人上已经是相同素材时可继续使用。

当前主程序保留最低力度 SOFT、方向图片、丢牌搜索、搜索时的墨镜表情、开心/傻气宏和语音动作同步。语音配置及素材校验见 `vex_aim/sounds/README.txt` 和 `voice_manifest.json`。

## Upload the NodeMCU firmware

Arduino IDE 打开 `firmware/receiving_zone_ir/receiving_zone_ir.ino`。

- Board: NodeMCU 1.0 (ESP-12E Module)
- Port: 当前为 COM5，以实际连接为准
- Serial baud rate: 115200
- Infrared digital input: D5 / GPIO14，LOW 表示检测到物体
- Servo signal: D4

草图文件名与所在文件夹名称保持一致，符合 Arduino IDE 的项目组织方式。接线、诊断输出和上传步骤见同目录 `README.txt`。

## Working copy

后续可统一使用本目录中的文件进行开发和运行。原目录保留作参考，不会自动与新副本同步；需要更新时请明确选择正在维护的版本。
