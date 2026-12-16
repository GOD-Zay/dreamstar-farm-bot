"""农场任务注册中心。

后续扩展新功能（如养殖 ranch、除草 weed、补种子 shop 等）只需在此处添加到 TASK_REGISTRY。
"""

from __future__ import annotations

from typing import Dict, Type

from .base import BaseFarmTask
from .harvest import HarvestTask
from .plant import PlantTask
from .water import WaterTask

TASK_REGISTRY: Dict[str, Type[BaseFarmTask]] = {
    HarvestTask.name: HarvestTask,
    PlantTask.name: PlantTask,
    WaterTask.name: WaterTask,
}

__all__ = [
    "BaseFarmTask",
    "HarvestTask",
    "PlantTask",
    "WaterTask",
    "TASK_REGISTRY",
]
