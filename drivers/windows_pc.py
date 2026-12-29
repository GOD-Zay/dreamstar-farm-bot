"""Windows PC 端 / 网页云游戏驱动（支持前台键鼠模拟与 Win32 后台无感运行双模式）。

核心能力：
1. 后台无感运行模式 (`background_mode=True`，默认开启，针对 WeGame PC 原生 UnrealWindow 客户端)：
   - 后台穿透截屏：采用 Win32 `PrintWindow(PW_RENDERFULLCONTENT)` 直接抓取游戏窗口 DWM 渲染表面，
     即使《元梦之星》被浏览器、微信、视频或办公软件**完全遮挡在后台**也能正常截图（注意：切勿最小化到任务栏）；
   - 后台静默按键：WASD 走位、R 复位、Q 交互/上下车、E 收金币、Space 跳车、Esc 关弹窗等（占 98% 操作）
     全部通过 `PostMessageW(WM_KEYDOWN/WM_KEYUP)` 定向投递给游戏句柄，**零焦点抢占、零鼠标移动、绝不干扰打字办公**；
   - 后台穿透点击：针对少数无快捷键的 UI 按钮（如选种子、确认弹窗），向游戏窗口定向发送 `WM_ACTIVATE` 与
     `PostMessageW(WM_LBUTTONDOWN/WM_LBUTTONUP)` 配合 65ms 瞬时光标脉冲后立即归位（不触发全局物理点击，
     遮挡在游戏上方的其他窗口不会被点击也不会丢焦点；若检测到用户正在按住鼠标拖拽则自动礼让等待）；
   - 关显示器与防睡眠保活：运行期间自动调用 `SetThreadExecutionState` 阻止系统自动睡眠断连，
     **直接按显示器物理电源键关屏可 100% 正常挂机运行**（请勿最小化游戏窗口或按 Win+L 锁屏）。
2. 前台标准模式 (`background_mode=False`，兼容网页云游戏等无独立 UnrealWindow 的场景)：
   - 使用 `mss` 屏幕区域高速截图 + `pyautogui` 标准前台键鼠控制。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import os
import time
from typing import Dict, Optional, Tuple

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

VK_CODE_MAP: Dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "alt": 0x12,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    " ": 0x20,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
}

# Win32 常量
WM_ACTIVATE = 0x0006
WM_SETFOCUS = 0x0007
WM_ACTIVATEAPP = 0x001C
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001
SW_SHOWNOACTIVATE = 4
SW_RESTORE = 9
PW_RENDERFULLCONTENT = 0x00000002
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class WindowsPCDriver(DeviceDriver):
    """Windows PC 端驱动（支持 Win32 后台无感运行与前台模拟双模式）。"""

    platform_name = "pc"

    def __init__(
        self,
        window_title: str = "元梦之星",
        monitor_index: int = 1,
        background_mode: bool = True,
    ) -> None:
        self.window_title = window_title.strip()
        self.monitor_index = monitor_index
        self.background_mode = bool(background_mode)
        self._mss = None
        self._pyautogui = None
        self._pygetwindow = None
        self._hwnd: Optional[int] = None
        self._keep_awake_active = False

    @staticmethod
    def _resolve_vk(key: str) -> int:
        k = key.lower().strip()
        if k in VK_CODE_MAP:
            return VK_CODE_MAP[k]
        if len(k) == 1 and ("a" <= k <= "z" or "0" <= k <= "9"):
            return ord(k.upper())
        if k.startswith("f") and k[1:].isdigit():
            fn = int(k[1:])
            if 1 <= fn <= 12:
                return 0x70 + fn - 1
        return ord(k[0].upper()) if k else 0x20

    def _enable_keep_awake(self) -> None:
        """阻止系统自动进入睡眠中断挂机（不影响用户手动按显示器物理开关关屏）。"""
        if os.name != "nt":
            return
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(
                ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
            )
            self._keep_awake_active = True
        except Exception:
            pass

    def _disable_keep_awake(self) -> None:
        if os.name != "nt" or not self._keep_awake_active:
            return
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        except Exception:
            pass
        self._keep_awake_active = False

    def _find_hwnd_win32(self) -> Optional[int]:
        """使用 Win32 EnumWindows 精确查找《元梦之星》主窗口句柄（兼容被其他窗口完全遮挡的后台状态）。"""
        if os.name != "nt" or not self.window_title:
            return None

        user32 = ctypes.windll.user32
        exact_matches = []
        partial_matches = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            title = buf.value.strip()
            if not title or "控制台" in title:
                return True
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            w, h = rect.right - rect.left, rect.bottom - rect.top
            # 若窗口处于最小化状态 (-32000)，仍记录以便自动无激活恢复
            if not user32.IsIconic(hwnd) and (w <= 200 or h <= 200):
                return True
            if title == self.window_title:
                exact_matches.append(hwnd)
            elif self.window_title in title:
                partial_matches.append(hwnd)
            return True

        user32.EnumWindows(_enum_cb, 0)
        if exact_matches:
            return int(exact_matches[0])
        if partial_matches:
            return int(partial_matches[0])
        return None

    def _ensure_hwnd(self) -> Optional[int]:
        if os.name != "nt":
            return None
        user32 = ctypes.windll.user32
        if self._hwnd and user32.IsWindow(self._hwnd):
            if user32.IsIconic(self._hwnd):
                # 最小化时 DWM 会停止渲染 3D 画面，使用 SW_SHOWNOACTIVATE 静默恢复窗口且不抢当前前台焦点
                user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE if self.background_mode else SW_RESTORE)
                time.sleep(0.25)
            return self._hwnd

        self._hwnd = self._find_hwnd_win32()
        if self._hwnd and user32.IsIconic(self._hwnd):
            user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE if self.background_mode else SW_RESTORE)
            time.sleep(0.25)
        return self._hwnd

    def _prime_unreal_background_focus(self, hwnd: int) -> None:
        """在不改变系统前台窗口的前提下，通知 Unreal Slate 保持内部输入路由活跃。"""
        user32 = ctypes.windll.user32
        user32.SendMessageW(hwnd, WM_ACTIVATEAPP, 1, 0)
        user32.SendMessageW(hwnd, WM_ACTIVATE, 1, 0)
        user32.SendMessageW(hwnd, WM_SETFOCUS, 0, 0)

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
        self._pyautogui.FAILSAFE = not self.background_mode

        try:
            import pygetwindow as gw

            self._pygetwindow = gw
        except ImportError:
            self._pygetwindow = None

        self._enable_keep_awake()
        hwnd = self._ensure_hwnd()

        if self.background_mode and hwnd is not None:
            self._prime_unreal_background_focus(hwnd)
            region = self._get_capture_region()
            logger.info(
                "Windows PC 驱动已就绪【后台无感模式 ✔：不抢焦点 / 支持窗口遮挡与物理关显示器】，目标句柄=%d, 尺寸=%dx%d",
                hwnd,
                region["width"],
                region["height"],
            )
            return

        win = self._find_target_window()
        if win is not None and hasattr(win, "_hWnd"):
            try:
                ctypes.windll.user32.ShowWindow(win._hWnd, SW_RESTORE)
                ctypes.windll.user32.SetForegroundWindow(win._hWnd)
                time.sleep(0.25)
            except Exception:
                pass

        region = self._get_capture_region()
        if win is not None:
            try:
                self.tap(int(region["width"] * 0.51), int(region["height"] * 0.072))
                time.sleep(0.15)
            except Exception:
                pass
        logger.info(
            "Windows PC 驱动已就绪【前台模式】，捕获区域: left=%d, top=%d, width=%d, height=%d",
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
            and "控制台" not in w.title
            and w.width > 200
            and w.height > 200
            and not getattr(w, "isMinimized", False)
        ]

        for win in valid:
            if win.title.strip() == self.window_title:
                return win
        for win in valid:
            if self.window_title in win.title:
                return win
        return None

    def _get_capture_region(self) -> Dict[str, int]:
        hwnd = self._ensure_hwnd()
        if hwnd is not None and os.name == "nt":
            rect = wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
            w = max(1, int(rect.right - rect.left))
            h = max(1, int(rect.bottom - rect.top))
            if w > 200 and h > 200:
                return {"left": int(rect.left), "top": int(rect.top), "width": w, "height": h}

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

    def _grab_background_window(self, hwnd: int) -> Optional[np.ndarray]:
        """通过 Win32 PrintWindow(PW_RENDERFULLCONTENT) 截取被遮挡的后台游戏窗口画面。"""
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32

        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        w = int(rect.right - rect.left)
        h = int(rect.bottom - rect.top)
        if w <= 200 or h <= 200:
            return None

        hdc_win = user32.GetWindowDC(hwnd)
        if not hdc_win:
            return None
        hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
        hbmp = gdi32.CreateCompatibleBitmap(hdc_win, w, h)
        old_obj = gdi32.SelectObject(hdc_mem, hbmp)
        try:
            ok = user32.PrintWindow(hwnd, hdc_mem, PW_RENDERFULLCONTENT)
            if not ok:
                return None

            bmi = _BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.biWidth = w
            bmi.biHeight = -h  # top-down DIB
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            bmi.biCompression = 0

            buf = ctypes.create_string_buffer(w * h * 4)
            lines = gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), 0)
            if lines != h:
                return None
            img = np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 4))[:, :, :3].copy()
            if float(img.mean()) < 1.5:
                return None
            return img
        finally:
            gdi32.SelectObject(hdc_mem, old_obj)
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(hwnd, hdc_win)

    def screenshot(self) -> np.ndarray:
        if self._mss is None:
            self.connect()
        assert self._mss is not None

        if self.background_mode and os.name == "nt":
            hwnd = self._ensure_hwnd()
            if hwnd is not None:
                bg_img = self._grab_background_window(hwnd)
                if bg_img is not None:
                    return bg_img

        region = self._get_capture_region()
        raw = self._mss.grab(region)
        img_bgra = np.asarray(raw)
        return cv2.cvtColor(img_bgra, cv2.COLOR_BGRA2BGR)

    def _to_screen_point(self, x: int, y: int) -> Tuple[int, int]:
        region = self._get_capture_region()
        return region["left"] + int(x), region["top"] + int(y)

    @staticmethod
    def _wait_if_user_dragging_mouse(max_wait_sec: float = 1.2) -> None:
        """若用户当前正按住鼠标左键/右键拖拽窗口或选区，短暂礼让等待松开后再执行瞬时脉冲点击。"""
        if os.name != "nt":
            return
        user32 = ctypes.windll.user32
        t0 = time.monotonic()
        while time.monotonic() - t0 < max_wait_sec:
            left_held = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
            right_held = bool(user32.GetAsyncKeyState(0x02) & 0x8000)
            if not left_held and not right_held:
                return
            time.sleep(0.05)

    def tap(self, x: int, y: int) -> None:
        if self._pyautogui is None:
            self.connect()
        assert self._pyautogui is not None

        if self.background_mode and os.name == "nt":
            hwnd = self._ensure_hwnd()
            if hwnd is not None:
                user32 = ctypes.windll.user32
                self._wait_if_user_dragging_mouse()

                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                sx = int(rect.left) + int(x)
                sy = int(rect.top) + int(y)

                cpt = wintypes.POINT(sx, sy)
                user32.ScreenToClient(hwnd, ctypes.byref(cpt))
                lparam = ((int(cpt.y) & 0xFFFF) << 16) | (int(cpt.x) & 0xFFFF)

                old_pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(old_pt))
                try:
                    # 仅设置光标坐标供 UE4 Slate 内部读取，不发送全局物理 mouse_event，遮挡窗口不会被点击也不抢焦点
                    user32.SetCursorPos(sx, sy)
                    self._prime_unreal_background_focus(hwnd)
                    user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, lparam)
                    time.sleep(0.030)
                    user32.PostMessageW(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lparam)
                    time.sleep(0.035)
                    user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lparam)
                    time.sleep(0.015)
                    neutral_lparam = ((12 & 0xFFFF) << 16) | (12 & 0xFFFF)
                    user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, neutral_lparam)
                    time.sleep(0.010)
                finally:
                    user32.SetCursorPos(old_pt.x, old_pt.y)
                return

        sx, sy = self._to_screen_point(x, y)
        self._pyautogui.moveTo(sx, sy)
        time.sleep(0.08)
        self._pyautogui.mouseDown()
        time.sleep(0.05)
        self._pyautogui.mouseUp()

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        if self._pyautogui is None:
            self.connect()
        assert self._pyautogui is not None

        if self.background_mode and os.name == "nt":
            hwnd = self._ensure_hwnd()
            if hwnd is not None:
                user32 = ctypes.windll.user32
                self._wait_if_user_dragging_mouse()
                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                old_pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(old_pt))
                steps = max(5, int(duration_ms // 30))
                dt = max(0.015, (duration_ms / 1000.0) / steps)
                try:
                    self._prime_unreal_background_focus(hwnd)
                    for i in range(steps + 1):
                        t = i / float(steps)
                        sx = int(rect.left + x1 + (x2 - x1) * t)
                        sy = int(rect.top + y1 + (y2 - y1) * t)
                        cpt = wintypes.POINT(sx, sy)
                        user32.ScreenToClient(hwnd, ctypes.byref(cpt))
                        lp = ((int(cpt.y) & 0xFFFF) << 16) | (int(cpt.x) & 0xFFFF)
                        user32.SetCursorPos(sx, sy)
                        if i == 0:
                            user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, lp)
                            time.sleep(0.02)
                            user32.PostMessageW(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lp)
                        else:
                            user32.PostMessageW(hwnd, WM_MOUSEMOVE, MK_LBUTTON, lp)
                        time.sleep(dt)
                    user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lp)
                    time.sleep(0.02)
                finally:
                    user32.SetCursorPos(old_pt.x, old_pt.y)
                return

        sx1, sy1 = self._to_screen_point(x1, y1)
        sx2, sy2 = self._to_screen_point(x2, y2)
        self._pyautogui.moveTo(sx1, sy1)
        self._pyautogui.dragTo(sx2, sy2, duration=max(duration_ms / 1000.0, 0.1), button="left")

    def press_key(self, key: str, hold_sec: float = 0.08) -> None:
        if self._pyautogui is None:
            self.connect()
        assert self._pyautogui is not None

        if self.background_mode and os.name == "nt":
            hwnd = self._ensure_hwnd()
            if hwnd is not None:
                user32 = ctypes.windll.user32
                vk = self._resolve_vk(key)
                scan = user32.MapVirtualKeyW(vk, 0)
                lparam_down = 1 | (scan << 16)
                lparam_up = 1 | (scan << 16) | (1 << 30) | (1 << 31)
                user32.PostMessageW(hwnd, WM_KEYDOWN, vk, lparam_down)
                try:
                    time.sleep(max(0.02, hold_sec))
                finally:
                    user32.PostMessageW(hwnd, WM_KEYUP, vk, lparam_up)
                return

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
        self._disable_keep_awake()
        if self._mss is not None:
            self._mss.close()
            self._mss = None
