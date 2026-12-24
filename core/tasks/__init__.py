"""农场任务注册中心。

已注册全农场 16 大任务模块：
- npc:         全图不固定位置 NPC 对话领礼（头顶礼物盒 / '...' 三点气泡视觉追踪 + 随行伙伴领奖）
- pet:         田地与牧场中间的宠物小屋饥饿检测与自动喂食
- aquarium:    钓鱼台左侧大型玻璃水族箱自动收集储蓄金币
- ranch_gift:  桥右弹射器飞抵牧场右侧码头栈道领取礼物宝箱（采购船宝箱 + 码头访客 NPC）
- cabin:       进入农场小屋室内巡检全部 6 台加工机器（收成品 + 自动续投原料）并安全出门
- restaurant:  进入星宝餐厅室内（收离店金币 + 检查食谱 + 开始经营/补充食材）并安全出门
- cart:        农耕小推车全自动作业（自动收种浇 + 仙品绕行 + 牧场收割补饲料 + 鱼塘岸边静止钓鱼）
- patrol_farm: 全农田激光标定巡田（逐格精准收菜 + 种菜 + 浇水 + 仙品作物保护）
- ranch:       牧场全区域 15 格动物养殖巡检（收获动物产物 + 饥饿自动补粮）
- fishing:     110米鱼塘全自动清塘钓鱼（自动抛竿 + 25FPS 金黄咬钩识别秒提竿）
- bless:       神像每日自动祈福（三大精灵选择）
- hotspring:   桥右弹射器直飞农场深处牛奶温泉坐下泡澡涨经验（循环挂机期间全程泡澡）
- miracle_farm: 从起始点向右进入奇迹农场（小旋风一键全收 + 田间自动采摘巡收 + 果实仓库批量出售 + 返回星宝农场）
- sell:        仓库自动分类批量售卖（作物 / 动物 / 水产 / 加工）
- harvest:     独立单点/一键收菜
- plant:       独立单点/一键种菜
- water:       独立单点/一键浇水
"""

from __future__ import annotations

from typing import Dict, Type

from .aquarium import AquariumTask
from .base import BaseFarmTask
from .bless import BlessStatueTask
from .cabin import CabinProcessorTask
from .cart import FarmCartTask
from .fishing import FishingTask
from .harvest import HarvestTask
from .hotspring import HotSpringTask
from .miracle_farm import MiracleFarmTask
from .npc import NpcGiftTask
from .patrol_farm import PatrolFarmTask
from .pet import PetFeedTask
from .plant import PlantTask
from .ranch import RanchTask
from .ranch_gift import RanchGiftTask
from .restaurant import RestaurantTask
from .sell import SellWarehouseTask
from .water import WaterTask

TASK_REGISTRY: Dict[str, Type[BaseFarmTask]] = {
    NpcGiftTask.name: NpcGiftTask,
    PetFeedTask.name: PetFeedTask,
    AquariumTask.name: AquariumTask,
    RanchGiftTask.name: RanchGiftTask,
    CabinProcessorTask.name: CabinProcessorTask,
    RestaurantTask.name: RestaurantTask,
    FarmCartTask.name: FarmCartTask,
    PatrolFarmTask.name: PatrolFarmTask,
    RanchTask.name: RanchTask,
    FishingTask.name: FishingTask,
    BlessStatueTask.name: BlessStatueTask,
    MiracleFarmTask.name: MiracleFarmTask,
    HotSpringTask.name: HotSpringTask,
    SellWarehouseTask.name: SellWarehouseTask,
    HarvestTask.name: HarvestTask,
    PlantTask.name: PlantTask,
    WaterTask.name: WaterTask,
}

__all__ = [
    "BaseFarmTask",
    "NpcGiftTask",
    "PetFeedTask",
    "AquariumTask",
    "RanchGiftTask",
    "CabinProcessorTask",
    "RestaurantTask",
    "FarmCartTask",
    "PatrolFarmTask",
    "RanchTask",
    "FishingTask",
    "BlessStatueTask",
    "MiracleFarmTask",
    "HotSpringTask",
    "SellWarehouseTask",
    "HarvestTask",
    "PlantTask",
    "WaterTask",
    "TASK_REGISTRY",
]
