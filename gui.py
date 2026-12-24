"""元梦之星 · 星宝农场图形化控制面板独立启动入口。

运行方式：
  python gui.py
或直接双击根目录的 run_gui.bat。
"""

from __future__ import annotations

import sys

from core.gui import launch_gui

if __name__ == "__main__":
    sys.exit(launch_gui())
