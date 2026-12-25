"""Windows PC 端 / 网页云游戏驱动。

使用 mss 进行高速截图，支持通过窗口标题精确匹配定位游戏窗口（优先精确匹配，
避免误抓标题含同名关键字的浏览器/编辑器窗口），并使用 pyautogui 执行点击、拖拽与 WASD 移动。
"""

from __future__ import annotations

import logging
import time
from typing import Dict, Tuple

import cv2
import numpy as np

from .base import DeviceDriver

logger = logging.getLogger(__name__)

DIRECTION_KEY_MAP = {
    "up": "w",
    "down": "s",
    "left": "a",
    "right": "d",
    "w": "w",
    "s": "s",
    "a": "a",
    "d": "d",
}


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

        win = self._find_target_window()
        if win is not None and hasattr(win, "_hWnd"):
            try:
                import ctypes

                ctypes.windll.user32.ShowWindow(win._hWnd, 9)
                ctypes.windll.user32.SetForegroundWindow(win._hWnd)
                time.sleep(0.25)
            except Exception:
                pass

        region = self._get_capture_region()
        if win is not None:
            try:
                # 轻点顶部中央金币数值底栏 (0.51*W, 0.072*H)：属于纯只读 HUD 控件，既能 100% 激活 UE 客户端键盘焦点，又不会穿透点击到室内 3D 墙纸家具
                self.tap(int(region["width"] * 0.51), int(region["height"] * 0.072))
                time.sleep(0.15)
            except Exception:
                pass
        logger.info(
            "Windows PC 驱动已就绪，捕获区域: left=%d, top=%d, width=%d, height=%d",
            region["left"],
            region["top"],
            region["width"],
            region["height"],
        )

    def _find_target_window(self):
        if not self._pygetwindow or not self.window_title:
            return None

        all_windows = self._pygetwindow.getAllWindows()
        valid = [
            w
            for w in all_windows
            if w.title
            and w.width > 200
            and w.height > 200
            and not getattr(w, "isMinimized", False)
        ]

        # 1. 优先精确匹配窗口标题（避免误抓标题中包含“元梦之星”的浏览器或编辑器）
        for win in valid:
            if win.title.strip() == self.window_title:
                return win

        # 2. 回退到子串匹配
        for win in valid:
            if self.window_title in win.title:
                return win
        return None

    def _get_capture_region(self) -> Dict[str, int]:
        win = self._find_target_window()
        if win is not None:
            return {
                "left": int(win.left),
                "top": int(win.top),
                "width": int(win.width),
                "height": int(win.height),
            }

        if self.window_title:
            logger.warning(
                "未找到标题匹配 '%s' 的可见窗口，回退到显示器 #%d 全屏。",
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
        # 先移动光标并停留数帧，确保 Unreal Engine Slate UI 更新 HoveredWidget 后再按下抬起
        self._pyautogui.moveTo(sx, sy)
        time.sleep(0.08)
        self._pyautogui.mouseDown()
        time.sleep(0.05)
        self._pyautogui.mouseUp()

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        if self._pyautogui is None:
            self.connect()
        assert self._pyautogui is not None

        sx1, sy1 = self._to_screen_point(x1, y1)
        sx2, sy2 = self._to_screen_point(x2, y2)
        self._pyautogui.moveTo(sx1, sy1)
        self._pyautogui.dragTo(sx2, sy2, duration=max(duration_ms / 1000.0, 0.1), button="left")

    def press_key(self, key: str, hold_sec: float = 0.08) -> None:
        if self._pyautogui is None:
            self.connect()
        assert self._pyautogui is not None

        k = key.lower().strip()
        self._pyautogui.keyDown(k)
        try:
            time.sleep(max(0.02, hold_sec))
        finally:
            self._pyautogui.keyUp(k)

    def move(self, direction: str, duration_sec: float = 0.45) -> None:
        key = DIRECTION_KEY_MAP.get(direction.lower().strip())
        if not key:
            logger.warning("未知的移动方向: %s", direction)
            return
        self.press_key(key, hold_sec=max(0.05, duration_sec))

    def close(self) -> None:
        if self._mss is not None:
            self._mss.close()
            self._mss = None
