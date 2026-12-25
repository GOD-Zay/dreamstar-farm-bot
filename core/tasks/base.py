"""农场任务抽象基类与通用视觉区域辅助函数。

后续如需扩展新功能，只需在 core/tasks/ 下新建任务类继承 BaseFarmTask，
并在 core/tasks/__init__.py 中注册即可，无需修改任何平台驱动代码。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Dict

import numpy as np

from core.vision import ROI, MatchResult

if TYPE_CHECKING:
    from core.bot import FarmBot


def _action_button_roi(screen: np.ndarray) -> ROI:
    """右下角主交互大圆按钮 ROI。"""
    h, w = screen.shape[:2]
    return (int(w * 0.80), int(h * 0.70), w, h)


def _info_card_roi(screen: np.ndarray) -> ROI:
    """左上角地块/动物/设备信息卡 ROI。"""
    h, w = screen.shape[:2]
    return (0, int(h * 0.15), int(w * 0.22), int(h * 0.46))


def _has_white_info_card(screen: np.ndarray) -> bool:
    """快速检测左上角是否弹出了白色信息卡（靠近地块、动物、加工器或居民小屋时弹出）。"""
    h, w = screen.shape[:2]
    patch = screen[int(h * 0.21) : int(h * 0.34), int(w * 0.015) : int(w * 0.095)]
    if patch.size == 0:
        return False
    white_ratio = float(np.mean(np.all(patch > 205, axis=2)))
    return white_ratio > 0.22


def _is_yellow_button(screen: np.ndarray, match: MatchResult) -> bool:
    """校验匹配到的确认/选择按钮区域确实是亮黄色高亮按钮（排除灰底不可点状态）。"""
    x1, y1, x2, y2 = match.box
    h, w = screen.shape[:2]
    patch = screen[max(0, y1) : min(h, y2), max(0, x1) : min(w, x2)]
    if patch.size == 0:
        return False
    mean_b, mean_g, mean_r = patch.mean(axis=(0, 1))
    return bool(mean_r > 185 and mean_g > 170 and mean_b < 140)


class BaseFarmTask(ABC):
    """农场任务抽象基类。"""

    name: str = "base"
    display_name: str = "基础任务"

    def __init__(self, task_cfg: Dict[str, Any]) -> None:
        self.cfg = task_cfg or {}

    @abstractmethod
    def run(self, bot: "FarmBot") -> int:
        """执行一次该任务，返回本次实际（或模拟）触发的有效操作次数。"""
