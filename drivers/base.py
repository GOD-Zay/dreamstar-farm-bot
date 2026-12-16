"""设备驱动抽象基类。

所有平台（Windows PC、Windows 安卓模拟器、安卓真机、iPhone iOS）均实现统一接口，
确保上层图像识别与农场业务逻辑（收菜/种菜/浇水/后续养殖）完全跨平台复用。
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

    def screen_size(self) -> Tuple[int, int]:
        """返回游戏画面尺寸 (width, height)。默认通过截屏获取。"""
        img = self.screenshot()
        h, w = img.shape[:2]
        return w, h

    def close(self) -> None:
        """释放驱动资源（子类可按需覆盖）。"""
        return None
