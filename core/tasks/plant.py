"""自动种菜任务（PlantTask）。

同时支持：
1. 3D 星宝农场右下角主交互按钮（手持种子直种 action_seed_ready.png / 打开养殖列表 action_plant_list.png）
2. 「一键种植」按钮（plant_all.png）
3. 画面内空地标识逐块种植（empty_plot.png）
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import BaseFarmTask
from .patrol_farm import _action_button_roi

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
        roi = _action_button_roi(screen)

        # 1. 优先尝试“一键种植”或 3D 主交互种植按钮
        if prefer_one_click:
            one_click = bot.vision.find_one(screen, "plant_all")
            if one_click is not None:
                logger.info("识别到【一键种植】按钮，开始执行一键种植。")
                bot.tap_match(one_click)
                actions += 1
                actions += self._select_seed_and_confirm(bot, seed_tpl)
                return actions

            seed_ready = bot.vision.find_one(screen, "action_seed_ready", roi=roi)
            if seed_ready is not None:
                logger.info("手持种子就绪，点击主按钮直接种植。")
                bot.tap_match(seed_ready)
                return 1

            plant_list = bot.vision.find_one(screen, "action_plant_list", roi=roi)
            if plant_list is not None:
                logger.info("识别到【空地种植入口】，打开养殖列表选择种子。")
                bot.tap_match(plant_list)
                actions += 1
                actions += self._select_seed_and_confirm(bot, seed_tpl)
                bot.tap_point(plant_list.x, plant_list.y, label="主按钮种植")
                bot.sleep()
                actions += 1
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
            logger.info("点击确认/选择种植按钮。")
            bot.tap_match(confirm)
            step_actions += 1

        return step_actions
