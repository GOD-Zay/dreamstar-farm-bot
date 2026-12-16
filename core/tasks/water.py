"""自动浇水任务（WaterTask）。

同时支持：
1. 3D 星宝农场右下角水壶主交互按钮（action_water.png）
2. 「一键浇水」按钮（water_all.png）
3. 画面内逐个水滴图标（water_icon.png）
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import BaseFarmTask
from .patrol_farm import _action_button_roi

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class WaterTask(BaseFarmTask):
    """星宝农场自动浇水任务。"""

    name = "water"
    display_name = "自动浇水"

    def run(self, bot: "FarmBot") -> int:
        prefer_one_click = bool(self.cfg.get("prefer_one_click", True))
        max_clicks = int(self.cfg.get("max_clicks_per_round", 25))

        actions = 0
        screen = bot.screenshot()

        # 1. 优先尝试“一键浇水”或 3D 右下角水壶按钮
        if prefer_one_click:
            for tpl, roi in (("water_all", None), ("action_water", _action_button_roi(screen))):
                one_click = bot.vision.find_one(screen, tpl, roi=roi)
                if one_click is not None:
                    logger.info("识别到浇水按钮 (%s)，执行浇水。", tpl)
                    bot.tap_match(one_click)
                    return 1

        # 2. 逐个点击待浇水的水滴图标
        icons = bot.vision.find_all(screen, "water_icon", max_count=max_clicks)
        if not icons:
            logger.info("当前画面未检测到需要浇水的作物。")
            return 0

        logger.info("检测到 %d 处待浇水作物，开始逐个浇水...", len(icons))
        for icon in icons:
            bot.tap_match(icon)
            actions += 1

        return actions
