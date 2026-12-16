"""Windows PC 端 / 网页云游戏驱动。

使用 mss 进行高速截图，支持通过窗口标题定位游戏窗口（相对坐标自动映射到屏幕坐标），
并使用 pyautogui 执行点击和拖拽滑动。
"""

from __future__ import annotations

import logging
from typing import Dict, Optional, Tuple

import cv2
import numpy as np

from .base import DeviceDriver

logger = logging.getLogger(__name__)


class WindowsPCDriver(DeviceDriver):
    """Windows PC 端驱动。"""

    platform_name = "pc"

    def __init__(self, window_title: str = "元梦之星", monitor_index: int = 1) -> None:
        self.window_title = window_title.strip()
        self.monitor_index = monitor_index
        self._mss = None
        self._pyautogui = None
        self._pygetwindow = None

    def connect(self) -> None:
        try:
            import mss
            import pyautogui
        except ImportError as exc:
            raise RuntimeError(
                "Windows PC 驱动缺少依赖，请先执行: pip install mss pyautogui pygetwindow"
            ) from exc

        self._mss = mss.mss()
        self._pyautogui = pyautogui
        self._pyautogui.FAILSAFE = True  # 鼠标移到屏幕左上角可紧急中止

        try:
            import pygetwindow as gw

            self._pygetwindow = gw
        except ImportError:
            self._pygetwindow = None
            logger.warning("未安装 pygetwindow，将使用显示器全屏区域截图。")

        region = self._get_capture_region()
        logger.info(
            "Windows PC 驱动已就绪，捕获区域: left=%d, top=%d, width=%d, height=%d",
            region["left"],
            region["top"],
            region["width"],
            region["height"],
        )

    def _get_capture_region(self) -> Dict[str, int]:
        if self._pygetwindow and self.window_title:
            windows = self._pygetwindow.getWindowsWithTitle(self.window_title)
            for win in windows:
                if win.width > 100 and win.height > 100 and not getattr(win, "isMinimized", False):
                    return {
                        "left": int(win.left),
                        "top": int(win.top),
                        "width": int(win.width),
                        "height": int(win.height),
                    }
            logger.warning(
                "未找到标题包含 '%s' 的可见窗口，回退到显示器 #%d 全屏。",
                self.window_title,
                self.monitor_index,
            )

        assert self._mss is not None
        monitors = self._mss.monitors
        idx = self.monitor_index if 1 <= self.monitor_index < len(monitors) else 1
        mon = monitors[idx]
        return {
            "left": int(mon["left"]),
            "top": int(mon["top"]),
            "width": int(mon["width"]),
            "height": int(mon["height"]),
        }

    def screenshot(self) -> np.ndarray:
        if self._mss is None:
            self.connect()
        assert self._mss is not None

        region = self._get_capture_region()
        raw = self._mss.grab(region)
        img_bgra = np.asarray(raw)
        return cv2.cvtColor(img_bgra, cv2.COLOR_BGRA2BGR)

    def _to_screen_point(self, x: int, y: int) -> Tuple[int, int]:
        region = self._get_capture_region()
        return region["left"] + int(x), region["top"] + int(y)

    def tap(self, x: int, y: int) -> None:
        if self._pyautogui is None:
            self.connect()
        assert self._pyautogui is not None

        sx, sy = self._to_screen_point(x, y)
        self._pyautogui.click(sx, sy)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        if self._pyautogui is None:
            self.connect()
        assert self._pyautogui is not None

        sx1, sy1 = self._to_screen_point(x1, y1)
        sx2, sy2 = self._to_screen_point(x2, y2)
        self._pyautogui.moveTo(sx1, sy1)
        self._pyautogui.dragTo(sx2, sy2, duration=max(duration_ms / 1000.0, 0.1), button="left")

    def close(self) -> None:
        if self._mss is not None:
            self._mss.close()
            self._mss = None
