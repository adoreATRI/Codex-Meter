## Codex Meter 2.0.0

本地用量看板，支持账号周额度、本机 Token 统计、个人周额度估算和分档桌面提醒。无需部署服务器。

- **Linux** 下载 `Codex-Meter-2.0.0-Linux.tar.gz`，解压后进入含 `Start.sh` 的文件夹，运行 `bash Start.sh`。需要 Python 3.10+，桌面通知需要 `notify-send`。
- **Windows 10 / 11 x64** 下载 `Codex-Meter-2.0.0-Windows-x64.zip`，完整解压并双击 `Codex-Meter.cmd`。内含 Python 运行环境。
- 启动后访问 http://127.0.0.1:18765/ ，点击“调整个人上限”，再用“测试通知”检查桌面提醒。

请在 Assets 中选择对应系统的发布包。升级前先退出旧版后台。个人周额度需要校准，多设备同时使用时估算可能有偏差。

[查看完整教程](https://github.com/adoreATRI/Codex-Meter/blob/v2.0.0/README.md)
