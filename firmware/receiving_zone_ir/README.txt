NodeMCU 红外收货检测固件

适用硬件
Arduino IDE 开发板：NodeMCU 1.0 (ESP-12E Module)。
红外模块数字信号 D -> NodeMCU D5 (GPIO14)。
检测到物体为 LOW；未检测到物体为 HIGH。
舵机信号继续使用 D4，供电及共地方式沿用已确认的接线。
此固件不使用 D6，也不需要超声波模块。

检测逻辑
每 75 ms 读取 D5。
LOW 持续至少 1500 ms 后，报告 ZONE OCCUPIED。
HIGH 持续至少 600 ms 后，报告 ZONE CLEAR。
状态变化立即报告，另外每 500 ms 发送一次状态心跳。
启动时先报告 ZONE UNKNOWN；初次状态确认仍需要上述防抖时间。
启动标识：FIRMWARE receiving_zone_ir v1.1 D5 LOW_ACTIVE。
每次状态报告前还有 IR D5=... candidate=... held_ms=... uptime_ms=... 诊断行。
held_ms 是当前候选电平维持时间；uptime_ms 是开发板运行时间。
如果反复看到启动标识且 uptime_ms 从很小的值重新开始，说明开发板在重启。
如果读数反复 HIGH/LOW 且 held_ms 无法达到防抖门槛，检查检测距离、旋钮与供电。
电脑会忽略这些诊断行，原有区域状态与奖励协议不受影响。
这些防抖时间、心跳以及原有舵机奖励过程与 receiving_zone_distance 版一致。
数字输入只表示检测与否，不提供距离或自动识别断线。

与电脑试验版配合
使用 routine_app_v3_3_trial.py，串口波特率为 115200。
固件只发区域状态，不发送 Distance: 消息；电脑会使用已有的区域状态接收逻辑。
界面显示 Receiving sensor / Area clear / Object detected，不再等待距离读数。
距离校准按钮在此模式下不可用，传感器检测范围由模块旋钮调整。
先清空收货区，再放入物体，才能形成新一轮检测资格。
视觉识别、卸货/后退确认、计分与重复计分防护保持原逻辑。
电脑端不再要求卸货后的视觉框稳定三秒；满足其余条件时立即确认本次交付。
达到目标分数后仍由电脑发送 REWARD，固件报告 Reward started/opened/closed。
单靠红外变成 LOW 不会直接加分或发放奖励。

上传与运行
1. 关闭 Python 试验版界面，释放 COM5。
2. Arduino IDE 打开本文件夹中的 receiving_zone_ir.ino，或复制其中完整内容到新草图。
3. 开发板选择 NodeMCU 1.0 (ESP-12E Module)，端口选择实际端口（当前为 COM5）。
4. 上传固件。
5. 可先用 115200 波特率串口监视器检查：移开物体应收到 ZONE CLEAR；
   遮挡并保持至少 1.5 秒应收到 ZONE OCCUPIED。
6. 关闭串口监视器，重新启动电脑试验版并选择 COM5。
   换固件后应重新启动电脑程序，避免沿用上一会话的距离模式与计分状态。
7. AIM 继续使用原 INT4098.aimpython；本次不需要重新下载机器人程序。
