# Codex Meter

在自己的电脑上查看 Codex 用量，给自己设定每周上限，快用完时收到桌面提醒。支持 Linux 桌面和 Windows x64，无需部署服务器。

## 下载与启动

从 [最新版本的 Assets](https://github.com/adoreATRI/Codex-Meter/releases/latest) 选择下表中的文件。GitHub 自动生成的 `Source code` 只含源码，不含 Windows 运行环境。

| 系统 | 下载 v2.0.0 | 启动方法 |
| --- | --- | --- |
| Linux | [Linux.tar.gz](https://github.com/adoreATRI/Codex-Meter/releases/download/v2.0.0/Codex-Meter-2.0.0-Linux.tar.gz) | 解压，在能看到 **`Start.sh`** 的目录打开终端，运行 `bash Start.sh`。注意大写 **S**。 |
| Windows 10 / 11 x64 | [Windows-x64.zip](https://github.com/adoreATRI/Codex-Meter/releases/download/v2.0.0/Codex-Meter-2.0.0-Windows-x64.zip) | 右键选择“全部提取”，进入解压后的文件夹，双击 **`Codex-Meter.cmd`**。已包含 Python。 |

Linux 需要 Python 3.10+ 和标准库 `sqlite3`。桌面通知需要 `notify-send`，Debian / Ubuntu 缺少时可运行 `sudo apt install libnotify-bin`。也可以在下载目录直接执行以下命令。

```bash
tar -xzf Codex-Meter-2.0.0-Linux.tar.gz
cd Codex-Meter-2.0.0-Linux
bash Start.sh
```

启动后浏览器会打开 [本机看板](http://127.0.0.1:18765/)。关闭网页后仍会统计和提醒，重新运行启动文件即可再次打开。需要登录自启或退出后台时，点右上角 **管理**。

## 设置个人提醒

1. 点 **调整个人上限**，填写自己计划使用的账号周额度比例。默认是 33.3%，三人均分时可直接使用。
2. 点 **提醒设置**，确认已启用桌面通知。默认在达到个人上限的 80%、95% 和 100% 时各提醒一次。还可以单独设置本机每周 Token 预算，填 0 关闭对应提醒。
3. 点 **保存设置**，再点 **测试通知**，确认系统能收到提醒。

例如，个人上限设为 **25%** 时，预计用掉账号整周额度的 **20%、23.75%、25%** 就会分别提醒。提醒不会暂停 Codex。

## 如何读懂看板

| 指标 | 含义 |
| --- | --- |
| 个人周额度 | 根据本机不同模型的 Token 用量和账号周额度变化估算。跟随账号重置时间，通常需要 3 个有效区间才能完成校准。 |
| 账号周额度 | 账号所有设备合计。优先通过已登录的 Codex CLI 查询，每 5 分钟更新一次。没有 CLI 时尝试读取本机日志里的额度快照。 |
| 本机 Token | 每约 30 秒检查当前用户的兼容日志，按北京时间周一 00:00 开始统计自然周预算。 |

**个人占比仅供参考。** 多台设备同时使用、模型变化或缺失日志都会影响估算，不能据此精确分账。三个指标不能相加。

## 常见问题

- **找不到 Start.sh**　检查下载的是否为上表的 Linux 压缩包。旧版 `Codex-Local` 目录不含此启动文件。
- **没有数据或显示“校准中”**　在同一系统用户下完成一次 Codex 对话，等待约 30 秒。确认 Codex CLI 已登录，或客户端在 `CODEX_HOME`（默认 `~/.codex`）下生成了兼容的用量记录。Windows 和 WSL 使用各自的数据目录。校准期间可先使用 Token 预算。
- **没有收到通知**　检查桌面通知权限和免打扰模式。账号读数过期或不可用时，额度提醒会暂停，本机 Token 预算仍可独立工作。
- **升级或移动目录**　先在“管理”里关闭登录自启并退出后台，解压新版本到固定位置，再启动并按需恢复自启。若旧版由系统服务管理，请先停用旧服务，避免占用 18765 端口。

看板仅监听本机地址。统计数据库不保存对话原文或登录令牌，无需上传日志。查询账号额度时，Codex CLI 会访问官方服务。设置、历史数据和运行日志 `service.log` 保存在 Linux 的 `${XDG_DATA_HOME:-~/.local/share}/codex-meter` 或 Windows 的 `%LOCALAPPDATA%\CodexMeter`。

## 从源码运行和打包

用 Python 3.10+ 在仓库根目录运行。Windows 可将下方的 `python3` 换成 `py -3`。

```bash
python3 -B app/launch.py
```

运行测试并构建两个系统的发布包及 `SHA256SUMS.txt` 到 `dist/`。

```bash
python3 -B tests/test_personal.py
python3 -B tests/test_portable.py
python3 -B scripts/build.py
```

构建脚本从 python.org 下载并校验 Windows 嵌入式 Python。离线构建时可通过 `--runtime /path/to/python-3.13.17-embed-amd64.zip` 指定同版本文件。Python 许可文件随 Windows 包附在 `app/runtime/LICENSE.txt`。
