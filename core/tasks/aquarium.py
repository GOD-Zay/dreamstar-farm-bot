"""钓鱼台左侧大型水族箱自动收集金币任务（AquariumTask）。

实机验证机制：
1. 从中心木桥 R 复位 -> 沿西侧直达通道越过西瓜屋前往钓鱼台左后方大型玻璃水族箱 (`left 2.55s -> up 11.20s`)；
2. 当水族箱存有储蓄金币（如『已储蓄满』）时，右侧 E 键交互圆钮亮起手托金币图标 (`btn_aquarium_collect_e`)；
3. 点击 E 按钮一键收取水族箱储蓄金币，清理可能的奖励提示后安全复位至中心木桥。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

import numpy as np

from core.vision import ROI
from .base import BaseFarmTask

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class AquariumTask(BaseFarmTask):
    """钓鱼台左侧大型水族箱自动收金币任务。"""

    name = "aquarium"
    display_name = "大型水族箱收集金币"

    def run(self, bot: "FarmBot") -> int:
        navigate = bool(self.cfg.get("navigate_from_origin", True))
        actions = 0

        if navigate:
            logger.info("复位至中心桥原点并前往钓鱼台左侧【大型水族箱】...")
            bot.reset_to_origin(cancel_hold=True)
            bot.move("left", 2.55)
            bot.move("up", 11.20)
            time.sleep(0.45)

        screen = bot.screenshot()
        h, w = screen.shape[:2]
        e_roi: ROI = (int(w * 0.83), int(h * 0.62), int(w * 0.96), int(h * 0.79))

        collect_btn = bot.vision.find_one(
            screen, "btn_aquarium_collect_e", threshold=0.45, roi=e_roi, edge=True
        )
        if collect_btn is not None:
            logger.info("识别到水族箱【收集金币按钮 E】(置信度 %.2f)，点击收取金币！", collect_btn.score)
            bot.tap_match(collect_btn, wait_after=False)
            actions += 1
            time.sleep(0.9)
        else:
            # 亮度圆环兜底：当站在水族箱前且 E 键白色高亮圆环出现时触发收集
            e_patch = screen[int(h * 0.655) : int(h * 0.760), int(w * 0.860) : int(w * 0.920)]
            if e_patch.size > 0 and float(np.mean(np.all(e_patch > 225, axis=2))) > 0.06:
                logger.info("检测到水族箱前 E 收集圆钮高亮，点击收取水族箱金币！")
                bot.trigger_e(screen)
                actions += 1
                time.sleep(0.9)
            else:
                logger.info("当前水族箱暂无可收取的储蓄金币。")

        if actions > 0:
            bot.clear_ui_and_rewards(max_attempts=3)
        if navigate:
            bot.reset_to_origin(cancel_hold=False)
        return actions
