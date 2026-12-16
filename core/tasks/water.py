"""自动浇水任务（WaterTask）。

执行策略：
1. 若开启 prefer_one_click 且画面中存在「一键浇水」(water_all.png)，优先点击一键浇水；
2. 否则扫描画面中所有需要浇水的水滴图标 (water_icon.png)，逐个点击完成浇水。
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import BaseFarmTask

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

        # 1. 优先尝试“一键浇水”
        if prefer_one_click:
            one_click = bot.vision.find_one(screen, "water_all")
            if one_click is not None:
                logger.info("识别到【一键浇水】按钮，直接执行一键浇水。")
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
