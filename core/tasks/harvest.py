"""自动收菜任务（HarvestTask）。

同时支持：
1. 3D 星宝农场右下角智能主交互按钮（action_harvest.png）
2. 「一键收获」按钮（harvest_all.png）
3. 画面内逐个成熟作物气泡（harvest_bubble.png）
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import BaseFarmTask
from .patrol_farm import _action_button_roi

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class HarvestTask(BaseFarmTask):
    """星宝农场自动收菜任务。"""

    name = "harvest"
    display_name = "自动收菜"

    def run(self, bot: "FarmBot") -> int:
        prefer_one_click = bool(self.cfg.get("prefer_one_click", True))
        max_clicks = int(self.cfg.get("max_clicks_per_round", 25))
        dismiss_popup = bool(self.cfg.get("dismiss_popup", True))

        actions = 0
        screen = bot.screenshot()

        # 1. 优先尝试“一键收获”或 3D 右下角主交互收获按钮
        if prefer_one_click:
            for tpl, roi in (("harvest_all", None), ("action_harvest", _action_button_roi(screen))):
                one_click = bot.vision.find_one(screen, tpl, roi=roi)
                if one_click is not None:
                    logger.info("识别到收获按钮 (%s)，执行收获。", tpl)
                    bot.tap_match(one_click)
                    actions += 1
                    if dismiss_popup:
                        self._dismiss_popups(bot)
                    return actions

        # 2. 逐块识别成熟作物气泡并点击
        bubbles = bot.vision.find_all(screen, "harvest_bubble", max_count=max_clicks)
        if not bubbles:
            logger.info("当前画面未检测到可收获的成熟作物。")
            return 0

        logger.info("检测到 %d 处可收获作物，开始逐个收获...", len(bubbles))
        for match in bubbles:
            bot.tap_match(match)
            actions += 1

        if dismiss_popup and actions > 0:
            self._dismiss_popups(bot)

        return actions

    def _dismiss_popups(self, bot: "FarmBot") -> None:
        screen = bot.screenshot()
        for tpl in ("popup_confirm", "popup_close"):
            found = bot.vision.find_one(screen, tpl)
            if found is not None:
                logger.info("检测到收获后弹窗按钮 (%s)，自动关闭。", tpl)
                bot.tap_match(found)
                break
