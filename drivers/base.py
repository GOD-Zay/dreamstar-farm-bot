"""设备驱动抽象基类。

所有平台（Windows PC、Windows 安卓模拟器、安卓真机、iPhone iOS）均实现统一接口，
确保上层图像识别与农场业务逻辑（巡田/收菜/种菜/浇水/养殖/售卖）完全跨平台复用。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Tuple

import numpy as np


class DeviceDriver(ABC):
    """跨平台设备控制驱动抽象基类。"""

    platform_name: str = "unknown"

    @abstractmethod
    def connect(self) -> None:
        """初始化并检查设备连接状态。"""

    @abstractmethod
    def screenshot(self) -> np.ndarray:
        """截取当前游戏画面，返回 OpenCV BGR 格式的 numpy 数组 (H, W, 3)。"""

    @abstractmethod
    def tap(self, x: int, y: int) -> None:
        """在游戏画面坐标系 (x, y) 处执行一次点击。"""

    @abstractmethod
    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        """在游戏画面坐标系内执行一次滑动操作。"""

    def press_key(self, key: str, hold_sec: float = 0.08) -> None:
        """发送键盘按键（仅 PC 端实现；移动端默认忽略）。"""
        return None

    def move(self, direction: str, duration_sec: float = 0.45) -> None:
        """控制角色朝指定方向移动（up | down | left | right）。

        默认实现面向移动端（通过左下角虚拟摇杆滑动）；PC 端子类覆盖为 WASD 键盘移动。
        """
        w, h = self.screen_size()
        cx, cy = int(w * 0.16), int(h * 0.74)
        offset = int(min(w, h) * 0.10)
        deltas = {
            "up": (0, -offset),
            "down": (0, offset),
            "left": (-offset, 0),
            "right": (offset, 0),
        }
        dx, dy = deltas.get(direction.lower().strip(), (0, 0))
        if dx == 0 and dy == 0:
            return
        self.swipe(cx, cy, cx + dx, cy + dy, duration_ms=max(100, int(duration_sec * 1000)))

    def screen_size(self) -> Tuple[int, int]:
        """返回游戏画面尺寸 (width, height)。默认通过截屏获取。"""
        img = self.screenshot()
        h, w = img.shape[:2]
        return w, h

    def close(self) -> None:
        """释放驱动资源（子类可按需覆盖）。"""
        return None
