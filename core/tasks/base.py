"""农场任务抽象基类。

后续如需扩展新功能（例如：牧场养殖喂食、动物收获、除草除虫、商店自动买种子），
只需在 core/tasks/ 下新建任务类继承 BaseFarmTask，并在 core/tasks/__init__.py 中注册即可，
无需修改任何平台驱动代码。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Dict

if TYPE_CHECKING:
    from core.bot import FarmBot


class BaseFarmTask(ABC):
    """农场任务抽象基类。"""

    name: str = "base"
    display_name: str = "基础任务"

    def __init__(self, task_cfg: Dict[str, Any]) -> None:
        self.cfg = task_cfg or {}

    @abstractmethod
    def run(self, bot: "FarmBot") -> int:
        """执行一次该任务，返回本次实际（或模拟）触发的有效操作次数。"""
