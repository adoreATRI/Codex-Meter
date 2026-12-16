"""Build both desktop releases from an explicit file list, with no user state."""

import argparse
import gzip
import hashlib
import io
from pathlib import Path
import tarfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "2.0.0"
PY_URL = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip"
PY_SHA256 = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
APP = (
    "local.py",
    "collector.py",
    "personal.py",
    "official.py",
    "desktop.py",
    "launch.py",
    "index.html",
    "meter.svg",
)
EPOCH = 1704067200


def runtime(path):
    if path:
        data = path.read_bytes()
    else:
        with urllib.request.urlopen(PY_URL, timeout=90) as stream:
            data = stream.read()
    if hashlib.sha256(data).hexdigest() != PY_SHA256:
        raise ValueError("Unexpected CPython archive checksum")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = {
            "app/runtime/" + name: z.read(name) for name in z.namelist() if not name.endswith("/")
        }
    files["app/runtime/python313._pth"] = b"python313.zip\r\n.\r\n..\r\n"
    return files


def make_files(windows, archive):
    files = {"app/" + n: (ROOT / "app" / n).read_bytes() for n in APP}
    guide = (ROOT / "scripts/guide.txt").read_text(encoding="utf-8")
    if windows:
        files.update(runtime(archive))
        files["Codex-Meter.cmd"] = (
            (ROOT / "Codex-Meter.cmd").read_text().replace("\n", "\r\n").encode()
        )
        text = guide.format(
            start="Windows 10/11 x64。完整解压，双击 Codex-Meter.cmd。\n内附 Python 3.13.17 x64，授权信息见 app\\runtime\\LICENSE.txt。",
            data=r"%LOCALAPPDATA%\CodexMeter",
        )
        files["使用说明.txt"] = text.replace("\n", "\r\n").encode("utf-8-sig")
    else:
        files["Start.sh"] = (ROOT / "Start.sh").read_bytes()
        files["使用说明.txt"] = guide.format(
            start="Linux 桌面需要 Python 3.10+ 和 sqlite3 标准库，通知需要 notify-send。\n解压后在含 Start.sh 的目录中打开终端，运行 bash Start.sh。注意大写 S。",
            data="~/.local/share/codex-meter 或 $XDG_DATA_HOME/codex-meter",
        ).encode()
    return files


def build(out, windows, archive):
    name = f"Codex-Meter-{VERSION}-" + ("Windows-x64" if windows else "Linux")
    target = out / (name + (".zip" if windows else ".tar.gz"))
    files = make_files(windows, archive)
    if windows:
        with zipfile.ZipFile(target, "w") as z:
            for n, raw in sorted(files.items()):
                info = zipfile.ZipInfo(name + "/" + n, (2024, 1, 1, 0, 0, 0))
                info.create_system = 0
                z.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    else:
        with target.open("wb") as f, gzip.GzipFile(
            fileobj=f, filename="", mode="wb", mtime=EPOCH
        ) as gz, tarfile.open(mode="w", fileobj=gz) as tar:
            for n, raw in sorted(files.items()):
                info = tarfile.TarInfo(name + "/" + n)
                info.size = len(raw)
                info.mtime = EPOCH
                info.mode = 0o755 if n == "Start.sh" else 0o644
                tar.addfile(info, io.BytesIO(raw))
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--runtime", type=Path, help="Verified CPython embeddable ZIP for offline builds"
    )
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    packages = [build(args.out, win, args.runtime) for win in [False, True]]
    checks = "".join(
        hashlib.sha256(file.read_bytes()).hexdigest() + "  " + file.name + "\n" for file in packages
    )
    (args.out / "SHA256SUMS.txt").write_bytes(checks.encode("ascii"))
    print(checks, end="")
