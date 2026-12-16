"""自动种菜任务（PlantTask）。

执行策略：
1. 若开启 prefer_one_click 且画面中存在「一键种植」(plant_all.png)：
   点击「一键种植」-> 如有种子选择面板则点击目标种子 (seed_target.png) -> 点击确认种植 (plant_confirm.png)；
2. 否则扫描画面中的空地/可种植标识 (empty_plot.png)，逐块点击并选择目标种子种植。
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import BaseFarmTask

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class PlantTask(BaseFarmTask):
    """星宝农场自动种菜任务。"""

    name = "plant"
    display_name = "自动种菜"

    def run(self, bot: "FarmBot") -> int:
        prefer_one_click = bool(self.cfg.get("prefer_one_click", True))
        max_clicks = int(self.cfg.get("max_clicks_per_round", 25))
        seed_tpl = str(self.cfg.get("seed_template", "seed_target")).strip()

        actions = 0
        screen = bot.screenshot()

        # 1. 优先尝试“一键种植”
        if prefer_one_click:
            one_click = bot.vision.find_one(screen, "plant_all")
            if one_click is not None:
                logger.info("识别到【一键种植】按钮，开始执行一键种植。")
                bot.tap_match(one_click)
                actions += 1
                actions += self._select_seed_and_confirm(bot, seed_tpl)
                return actions

        # 2. 逐块识别空地并点击种植
        plots = bot.vision.find_all(screen, "empty_plot", max_count=max_clicks)
        if not plots:
            logger.info("当前画面未检测到可种植的空地。")
            return 0

        logger.info("检测到 %d 块空地，开始逐块种植...", len(plots))
        for plot in plots:
            bot.tap_match(plot)
            actions += 1
            actions += self._select_seed_and_confirm(bot, seed_tpl)

        return actions

    def _select_seed_and_confirm(self, bot: "FarmBot", seed_tpl: str) -> int:
        """在弹出的种子栏中选择目标种子并确认种植（若模板存在）。"""
        step_actions = 0
        screen = bot.screenshot()

        if seed_tpl:
            seed = bot.vision.find_one(screen, seed_tpl)
            if seed is not None:
                logger.info("选择种子模板: %s", seed_tpl)
                bot.tap_match(seed)
                step_actions += 1
                screen = bot.screenshot()

        confirm = bot.vision.find_one(screen, "plant_confirm")
        if confirm is not None:
            logger.info("点击确认种植按钮。")
            bot.tap_match(confirm)
            step_actions += 1

        return step_actions
