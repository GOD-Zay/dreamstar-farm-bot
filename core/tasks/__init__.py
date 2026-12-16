"""农场任务注册中心。

已注册任务：
- patrol_farm: 3D 星宝农场智能巡田一条龙（收菜 + 种菜 + 浇水 + 仙品作物保护）
- harvest:     自动收菜
- plant:       自动种菜
- water:       自动浇水
- ranch:       牧场养殖巡检（收获动物产物 + 投喂饲料）
- sell:        仓库自动批量售卖（作物 / 动物 / 水产 / 加工）
"""

from __future__ import annotations

from typing import Dict, Type

from .base import BaseFarmTask
from .harvest import HarvestTask
from .patrol_farm import PatrolFarmTask
from .plant import PlantTask
from .ranch import RanchTask
from .sell import SellWarehouseTask
from .water import WaterTask

TASK_REGISTRY: Dict[str, Type[BaseFarmTask]] = {
    PatrolFarmTask.name: PatrolFarmTask,
    HarvestTask.name: HarvestTask,
    PlantTask.name: PlantTask,
    WaterTask.name: WaterTask,
    RanchTask.name: RanchTask,
    SellWarehouseTask.name: SellWarehouseTask,
}

__all__ = [
    "BaseFarmTask",
    "PatrolFarmTask",
    "HarvestTask",
    "PlantTask",
    "WaterTask",
    "RanchTask",
    "SellWarehouseTask",
    "TASK_REGISTRY",
]
