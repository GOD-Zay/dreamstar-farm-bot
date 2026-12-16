"""农场任务注册中心。

已注册全农场任务：
- patrol_farm: 全农田激光标定巡田（收菜 + 种菜 + 浇水 + 仙品作物保护）
- ranch:       牧场全区域养殖巡检（收获动物产物 + 饥饿自动补粮）
- fishing:     鱼塘全自动钓鱼（自动抛竿 + 高频金黄咬钩识别秒提竿）
- bless:       神像每日自动祈福（三大精灵选择）
- restaurant:  星宝餐厅自动巡检
- sell:        仓库自动批量售卖（作物 / 动物 / 水产 / 加工）
- harvest:     单点/一键收菜
- plant:       单点/一键种菜
- water:       单点/一键浇水
"""

from __future__ import annotations

from typing import Dict, Type

from .base import BaseFarmTask
from .bless import BlessStatueTask
from .fishing import FishingTask
from .harvest import HarvestTask
from .patrol_farm import PatrolFarmTask
from .plant import PlantTask
from .ranch import RanchTask
from .restaurant import RestaurantTask
from .sell import SellWarehouseTask
from .water import WaterTask

TASK_REGISTRY: Dict[str, Type[BaseFarmTask]] = {
    PatrolFarmTask.name: PatrolFarmTask,
    RanchTask.name: RanchTask,
    FishingTask.name: FishingTask,
    BlessStatueTask.name: BlessStatueTask,
    RestaurantTask.name: RestaurantTask,
    SellWarehouseTask.name: SellWarehouseTask,
    HarvestTask.name: HarvestTask,
    PlantTask.name: PlantTask,
    WaterTask.name: WaterTask,
}

__all__ = [
    "BaseFarmTask",
    "PatrolFarmTask",
    "RanchTask",
    "FishingTask",
    "BlessStatueTask",
    "RestaurantTask",
    "SellWarehouseTask",
    "HarvestTask",
    "PlantTask",
    "WaterTask",
    "TASK_REGISTRY",
]
