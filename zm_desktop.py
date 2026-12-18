#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Linux 桌面集成：把 zmcx 注册成桌面应用，让 Dock / 任务栏用上 logo.png。

GNOME（Wayland 与 X11）靠 .desktop 文件识别一个窗口属于哪个应用，图标也从
那里取，而不是从窗口自己身上取。所以光调用 set_icon 没用，必须：

  1. 在 ~/.local/share/applications/ 放一个 <APP_ID>.desktop，文件名与
     GTK 的 application_id 一致（Wayland 下这就是窗口的 app_id）；
  2. 图标以 APP_ID 为名装进 ~/.local/share/icons/hicolor/<尺寸>/apps/，
     .desktop 里 Icon= 写的也是这个名字。

也可以手动执行本文件（start.sh 和 zm_gui.py 启动时会自动做同样的事）：

    python3 zm_desktop.py            # 安装 / 更新
    python3 zm_desktop.py --check    # 只检查装好了没有
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from zm_core import APP_ID

APP_NAME = "郑码编码查询"
APP_COMMENT = "郑码编码查询：输入汉字查郑码"
ICON_NAME = APP_ID
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
SOURCE_DIR = Path(__file__).resolve().parent
LOGO_PATH = SOURCE_DIR / "logo.png"
START_SCRIPT = SOURCE_DIR / "start.sh"


def data_home() -> Path:
    """XDG_DATA_HOME，默认 ~/.local/share。"""
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")).expanduser()


def desktop_file() -> Path:
    return data_home() / "applications" / f"{APP_ID}.desktop"


def icon_theme_dir() -> Path:
    return data_home() / "icons" / "hicolor"


def _quote_exec(path: str) -> str:
    """按 Desktop Entry 规范给 Exec 里的路径加引号并转义。"""
    escaped = (
        path.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("`", "\\`")
        .replace("$", "\\$")
        .replace("%", "%%")
    )
    return f'"{escaped}"'


def desktop_entry_text() -> str:
    """生成的 .desktop 内容。"""
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        f"Name={APP_NAME}\n"
        "Name[en]=zmcx\n"
        "GenericName=Zhengma Code Lookup\n"
        "GenericName[en]=Zhengma Code Lookup\n"
        f"Comment={APP_COMMENT}\n"
        f"Exec={_quote_exec(str(START_SCRIPT))}\n"
        f"Path={SOURCE_DIR}\n"
        f"Icon={ICON_NAME}\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "Keywords=zmcx;zhengma;郑码;编码;查询;\n"
        "StartupNotify=true\n"
        f"StartupWMClass={APP_ID}\n"
    )


def _write_if_changed(path: Path, data: bytes) -> bool:
    """内容不变就不碰文件（免得每次启动都刷新 mtime）。返回是否写了。"""
    try:
        if path.is_file() and path.read_bytes() == data:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return True


def _targets_stale(target: Path, source_mtime: float) -> bool:
    try:
        return target.stat().st_mtime < source_mtime
    except OSError:
        return True


def _resize_with_pixbuf(source: Path, size: int) -> bytes | None:
    """用 GdkPixbuf 缩图；没有 PyGObject / GdkPixbuf 时返回 None。"""
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(source), size, size, True)
        ok, data = pixbuf.save_to_bufferv("png", [], [])
        return bytes(data) if ok else None
    except Exception:
        return None


def install_icons() -> list[Path]:
    """把 logo.png 装进 hicolor 图标主题。返回实际写入的文件。"""
    if not LOGO_PATH.is_file():
        return []
    source_mtime = LOGO_PATH.stat().st_mtime
    source_bytes = LOGO_PATH.read_bytes()
    hicolor = icon_theme_dir()
    apps_dir = hicolor / "apps"
    written: list[Path] = []
    for size in ICON_SIZES:
        target = hicolor / f"{size}x{size}" / "apps" / f"{ICON_NAME}.png"
        if not _targets_stale(target, source_mtime):
            continue
        data = _resize_with_pixbuf(LOGO_PATH, size)
        if data is None:
            # 没有 GdkPixbuf 就原样复制；图标主题按 256x256 一档找得到即可，
            # GTK 会自己缩到要用的尺寸。
            if size not in (256, 512):
                continue
            data = source_bytes
        if _write_if_changed(target, data):
            written.append(target)
    return written


def _refresh_caches() -> None:
    commands = []
    for tool in ("gtk4-update-icon-cache", "gtk-update-icon-cache"):
        exe = shutil.which(tool)
        if exe:
            commands.append([exe, "-f", "-t", str(icon_theme_dir())])
            break
    db = shutil.which("update-desktop-database")
    if db:
        commands.append([db, str(data_home() / "applications")])
    for command in commands:
        try:
            subprocess.run(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass


def install() -> bool:
    """安装/更新 .desktop 与图标。返回是否有变化。"""
    if not sys.platform.startswith("linux") or not LOGO_PATH.is_file():
        return False
    changed = False
    target = desktop_file()
    try:
        changed |= _write_if_changed(target, desktop_entry_text().encode("utf-8"))
    except OSError:
        return False
    written_icons = install_icons()
    changed |= bool(written_icons)
    if changed:
        _refresh_caches()
    return changed


def check() -> list[str]:
    """返回没装好的地方；空列表表示已就绪。"""
    problems = []
    if not LOGO_PATH.is_file():
        problems.append(f"缺少图标文件：{LOGO_PATH}")
    target = desktop_file()
    if not target.is_file():
        problems.append(f"缺少 .desktop：{target}")
    else:
        try:
            text = target.read_text(encoding="utf-8")
        except OSError as exc:
            problems.append(f"读不了 {target}：{exc}")
        else:
            if f"Exec={_quote_exec(str(START_SCRIPT))}" not in text:
                problems.append(f"{target} 的 Exec 不是当前目录，需要重新安装")
            if f"Icon={ICON_NAME}" not in text:
                problems.append(f"{target} 的 Icon 不是 {ICON_NAME}，需要重新安装")
    icon = icon_theme_dir() / "256x256" / "apps" / f"{ICON_NAME}.png"
    if not icon.is_file():
        problems.append(f"缺少图标：{icon}")
    return problems


def main(argv: list[str]) -> int:
    if any(arg in ("-h", "--help") for arg in argv[1:]):
        print(__doc__.strip())
        return 0
    if any(arg == "--check" for arg in argv[1:]):
        problems = check()
        if problems:
            for problem in problems:
                print(problem)
            return 1
        print(f"已安装：{desktop_file()}")
        print(f"图标主题：{icon_theme_dir()}")
        return 0
    changed = install()
    print(f"{'已更新' if changed else '已是最新'}：{desktop_file()}")
    print(f"图标：{LOGO_PATH} → {icon_theme_dir()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
