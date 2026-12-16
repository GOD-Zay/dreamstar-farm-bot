"""牧场养殖自动巡检任务（RanchTask）。

基于《元梦之星》牧场真实交互机制：
- 角色在牧场区域内走位巡检，检测右下角智能主交互按钮：
  1. 识别到成熟动物产物收获（action_harvest / ranch_harvest）-> 点击收获；
  2. 识别到投喂饲料（action_feed_ready / ranch_feed）-> 点击投喂。
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import BaseFarmTask
from .patrol_farm import _action_button_roi

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class RanchTask(BaseFarmTask):
    """星宝牧场养殖自动巡检（收获动物产物 + 投喂饲料）。"""

    name = "ranch"
    display_name = "牧场养殖巡检（收获/喂食）"

    def run(self, bot: "FarmBot") -> int:
        do_harvest = bool(self.cfg.get("do_harvest", True))
        do_feed = bool(self.cfg.get("do_feed", True))
        steps = int(self.cfg.get("patrol_steps", 4))
        step_sec = float(self.cfg.get("step_duration_sec", 0.6))
        action_th = float(self.cfg.get("action_threshold", 0.76))

        directions = ["right", "up", "left", "down"]
        actions = 0

        for idx in range(max(1, steps)):
            screen = bot.screenshot()
            roi = _action_button_roi(screen)

            if do_harvest:
                for tpl in ("ranch_harvest", "action_harvest"):
                    found = bot.vision.find_one(screen, tpl, threshold=action_th, roi=roi)
                    if found is not None:
                        logger.info("牧场识别到可收获产物 (%s)，点击收获。", tpl)
                        bot.tap_match(found)
                        actions += 1
                        screen = bot.screenshot()
                        break

            if do_feed:
                for tpl in ("ranch_feed", "action_feed_ready"):
                    found = bot.vision.find_one(screen, tpl, threshold=action_th, roi=roi)
                    if found is not None:
                        logger.info("牧场识别到可投喂饲料 (%s)，点击喂食。", tpl)
                        bot.tap_match(found)
                        actions += 1
                        break

            if idx < steps - 1:
                bot.move(directions[idx % len(directions)], duration_sec=step_sec)

        return actions
