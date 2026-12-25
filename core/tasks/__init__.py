"""农场任务注册中心。

已注册全农场 12 大核心任务模块（农田收菜/种菜/浇水与牧场收获/补饲料已统一收敛至农耕小推车 `cart`）：
- npc:          全图 5 位居民 NPC 礼物全收集（户外随行伙伴 + 过竹拱桥 5 栋居民小屋屋顶礼物雷达进屋领礼 + 户外访客）
- pet:          田地与牧场中间的宠物小屋饥饿检测与自动喂食
- aquarium:     钓鱼台左侧大型玻璃水族箱自动收集储蓄金币
- ranch_gift:   桥右弹射器飞抵牧场右侧码头栈道领取礼物宝箱（采购船宝箱 + 码头访客 NPC）
- cabin:        进入农场小屋室内逐台复位巡检全部 6 台加工机器（收成品 + 自动续投原料）并安全出门
- restaurant:   进入星宝餐厅室内（收离店金币 + 检查食谱 + 开始经营/补充食材）并安全出门
- cart:         农耕小推车统一农田与牧场全覆盖作业（农田收菜/种菜/浇水/仙品绕行 + 牧场15格收产物/自动补满饲料）
- fishing:      110米鱼塘全自动清塘钓鱼（自动抛竿 + 25FPS 金黄咬钩识别秒提竿）
- bless:        神像每日自动祈福（三大精灵选择）
- miracle_farm: 从起始点向右进入奇迹农场（小旋风一键全收 + 田间自动采摘巡收 + 果实仓库批量出售 + 返回星宝农场）
- hotspring:    桥右弹射器直飞农场深处牛奶温泉坐下泡澡 + 按 Q 喝茶领经验加成（循环挂机期间全程泡澡）
- sell:         仓库自动分类批量售卖（作物 / 动物 / 水产 / 加工）
"""

from __future__ import annotations

from typing import Dict, Type

from .aquarium import AquariumTask
from .base import BaseFarmTask
from .bless import BlessStatueTask
from .cabin import CabinProcessorTask
from .cart import FarmCartTask
from .fishing import FishingTask
from .hotspring import HotSpringTask
from .miracle_farm import MiracleFarmTask
from .npc import NpcGiftTask
from .pet import PetFeedTask
from .ranch_gift import RanchGiftTask
from .restaurant import RestaurantTask
from .sell import SellWarehouseTask

TASK_REGISTRY: Dict[str, Type[BaseFarmTask]] = {
    NpcGiftTask.name: NpcGiftTask,
    PetFeedTask.name: PetFeedTask,
    AquariumTask.name: AquariumTask,
    RanchGiftTask.name: RanchGiftTask,
    CabinProcessorTask.name: CabinProcessorTask,
    RestaurantTask.name: RestaurantTask,
    FarmCartTask.name: FarmCartTask,
    FishingTask.name: FishingTask,
    BlessStatueTask.name: BlessStatueTask,
    MiracleFarmTask.name: MiracleFarmTask,
    HotSpringTask.name: HotSpringTask,
    SellWarehouseTask.name: SellWarehouseTask,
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
    "FishingTask",
    "BlessStatueTask",
    "MiracleFarmTask",
    "HotSpringTask",
    "SellWarehouseTask",
    "TASK_REGISTRY",
]
