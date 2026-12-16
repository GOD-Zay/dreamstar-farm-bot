"""星宝餐厅巡检任务（RestaurantTask）。

实测机制：
1. 从中心桥按 R 复位 -> 沿西侧通道绕过花坛登上星宝餐厅木露台 (`left 2.6s -> up 3.4s -> left 4.2s -> up 2.6s`)；
2. 到达餐厅门口露台后，触发餐厅面板（按键 E 或点击门口管理按钮）检查餐厅收益/菜品状态，完成后安全返回农场原点。
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import BaseFarmTask

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class RestaurantTask(BaseFarmTask):
    """星宝餐厅自动巡检任务。"""

    name = "restaurant"
    display_name = "星宝餐厅巡检"

    def run(self, bot: "FarmBot") -> int:
        navigate = bool(self.cfg.get("navigate_from_origin", True))
        actions = 0

        if navigate:
            logger.info("复位至中心桥原点并前往左侧星宝餐厅...")
            bot.reset_to_origin(cancel_hold=True)
            bot.move("left", 2.60)
            bot.move("up", 3.40)
            bot.move("left", 4.20)
            bot.move("up", 2.60)
            bot.sleep(0.5)

        screen = bot.screenshot()
        h, w = screen.shape[:2]

        # 在餐厅露台左下角点击黄色刀叉菜单按钮 (0.035*W, 0.88*H)，避免按 E 误触门牌改名弹窗
        bot.tap_point(int(w * 0.035), int(h * 0.880), label="餐厅菜单看板")
        actions += 1
        bot.sleep(1.0)

        # 若餐厅面板内有领取收益/一键补货确认按钮则点击
        panel = bot.screenshot()
        for tpl in ("restaurant_claim", "popup_confirm"):
            found = bot.vision.find_one(panel, tpl, threshold=0.78)
            if found is not None:
                bot.tap_match(found)
                actions += 1

        bot.close_modals()
        if navigate:
            bot.reset_to_origin()
        return actions
