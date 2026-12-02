INT4098 语音槽位与同步等待

请把 sound1.mp3～sound8.mp3 分别上传到机器人 SOUND1～SOUND8 槽位。
主程序中的 SOUND1～SOUND8 对应机器人本地 sound1.mp3～sound8.mp3。
把 MP3 放在电脑文件夹中，不代表已上传到机器人。

SOUND1：sound1.mp3                 约 1.542 秒
SOUND2：sound2.mp3                            约 1.228 秒
SOUND3：sound3.mp3    约 2.848 秒
SOUND4：sound4.mp3  约 3.031 秒
SOUND5：sound5.mp3                   约 2.195 秒
SOUND6：sound6.mp3                  约 2.116 秒
SOUND7：sound7.mp3    约 2.978 秒
SOUND8：sound8.mp3                 约 2.143 秒

时长来自 MP3 音频帧，向上取整到毫秒，包含编码填充。
原始音频没有剪辑、转换或调整音量。
voice_manifest.json 记录原文件名、时长、大小和 SHA256，便于核对。

主程序设置：
VOICE_ACTION_SYNC = True：默认开启实际时长与状态联合等待。
VOICE_DURATIONS_SECONDS：按 SOUND1～SOUND8 顺序记录上面的时长。
AUDIO_START_MARGIN_SECONDS = 0.5：为音频启动和解码保留余量。
AUDIO_END_QUIET_SECONDS = 0.5：一般语音需连续确认静音。
AUDIO_FINAL_QUIET_SECONDS = 0.8：结束语音使用更长的静音确认。
AUDIO_IDLE_QUIET_SECONDS = 0.2：启动下一段前检查声音通道空闲。

任何一次 is_active() 返回 False，都不能单独放行下一动作。
如果声音一直没启动、一直忙或超过等待上限，程序停车并提示错误。
运行中的触屏停止继续有效；摆牌说明沿用原来的提前触屏不启动规则。

重新上传完全相同的音频不需要改变时长配置。
更换内容、语速或长度后，需要重新测量并更新 voice_manifest.json 和
INT4098.aimpython 中的 VOICE_DURATIONS_SECONDS，再重新下载主程序。
关闭 VOICE_ACTION_SYNC 会回到仅依赖播放状态的等待方式，不建议常规使用。
