"""牧场养殖全区域自动巡检任务（RanchTask）。

基于《元梦之星》牧场 15 格动物栖架实机交互与旋转菱形坐标标定：
1. 从中心木桥按 R 复位 -> 先绕过桥右星形摆件与木箱 (`up 1.45s -> right 1.30s`) 进入牧场左前缘；
2. 在多个纵向深度切片 `w_slices = [1.75, 2.45, 3.15, 3.85, 4.55, 5.25]` 上向右横扫 (`right`)，
   100% 覆盖全部 15 个动物栖架（包含右后角猫头鹰栖架）；
3. 单栖架闭环状态机：
   - 识别到右下角收获菜篮子 (action_harvest) -> 点击收获 -> 动态等待「丰收」横幅结束（最长 2.8s）并检测「饥饿」标签 (card_hungry)；
   - 识别到左上角「饥饿」标签 (card_hungry) + 右下角粮盆按钮 (action_feed_bowl) -> 立即一键补粮！
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, List, Optional

import numpy as np

from core.vision import MatchResult
from .base import BaseFarmTask
from .patrol_farm import _action_button_roi, _has_white_info_card, _info_card_roi

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class RanchTask(BaseFarmTask):
    """星宝牧场 15 格动物全自动收获与补粮巡检任务。"""

    name = "ranch"
    display_name = "牧场全区域养殖（收获/自动补粮）"

    def run(self, bot: "FarmBot") -> int:
        do_harvest = bool(self.cfg.get("do_harvest", True))
        do_feed = bool(self.cfg.get("do_feed", True))
        edge_th = float(self.cfg.get("edge_threshold", 0.42))
        navigate = bool(self.cfg.get("navigate_from_origin", True))

        if not navigate:
            return self._handle_current_animal(bot, do_harvest, do_feed, edge_th, require_card=False)

        w_slices: List[float] = list(
            self.cfg.get("w_slices", [1.75, 2.45, 3.15, 3.85, 4.55, 5.25, 5.80])
        )
        d_steps = int(self.cfg.get("d_steps", 7))
        d_step_sec = float(self.cfg.get("d_step_sec", 0.42))

        total_actions = 0
        for idx, w_depth in enumerate(w_slices):
            if bot.should_stop:
                break
            logger.info("[牧场扫描 切片 %d/%d] 深度 W=%.2fs", idx + 1, len(w_slices), w_depth)
            bot.reset_to_origin(cancel_hold=True)
            # 绕过桥右星形雕像与木箱，先进入牧场左侧无障碍通道再抵达对应深度向右横扫
            bot.move("up", 1.45)
            bot.move("right", 1.25)
            if w_depth > 1.45:
                bot.move("up", w_depth - 1.45)

            for step_i in range(d_steps):
                if bot.should_stop:
                    break
                total_actions += self._handle_current_animal(
                    bot, do_harvest, do_feed, edge_th, require_card=True
                )
                if step_i < d_steps - 1:
                    bot.move("right", d_step_sec, wait_after=True)

        bot.reset_to_origin(cancel_hold=True)
        return total_actions

    def _is_animal_hungry(self, bot: "FarmBot", screen: np.ndarray) -> bool:
        card_roi = _info_card_roi(screen)
        return bot.vision.find_one(screen, "card_hungry", threshold=0.76, roi=card_roi) is not None

    def _wait_for_hungry_bowl(
        self, bot: "FarmBot", edge_th: float, timeout_sec: float = 2.8
    ) -> Optional[MatchResult]:
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            screen = bot.screenshot()
            if self._is_animal_hungry(bot, screen):
                roi = _action_button_roi(screen)
                bowl = bot.vision.find_one(
                    screen, "action_feed_bowl", threshold=edge_th, roi=roi, edge=True
                )
                if bowl is not None:
                    return bowl
            time.sleep(0.18)
        return None

    def _handle_current_animal(
        self,
        bot: "FarmBot",
        do_harvest: bool,
        do_feed: bool,
        edge_th: float,
        require_card: bool = True,
    ) -> int:
        screen = bot.screenshot()
        if require_card and not _has_white_info_card(screen):
            return 0

        actions = 0
        harvested_now = False
        roi = _action_button_roi(screen)

        # 1. 收获成熟动物产物
        if do_harvest:
            harvest_btn = bot.vision.find_one(
                screen, "action_harvest", threshold=edge_th, roi=roi, edge=True
            )
            if harvest_btn is not None:
                logger.info("牧场识别到【动物可收获】(置信度 %.2f)，点击收获。", harvest_btn.score)
                bot.tap_match(harvest_btn, wait_after=False)
                actions += 1
                harvested_now = True
                if bot.dry_run:
                    return actions

        # 2. 投喂饥饿动物
        if do_feed:
            bowl_match: Optional[MatchResult] = None
            if harvested_now:
                bowl_match = self._wait_for_hungry_bowl(bot, edge_th, timeout_sec=2.8)
            else:
                screen = bot.screenshot()
                if self._is_animal_hungry(bot, screen):
                    bowl_match = bot.vision.find_one(
                        screen, "action_feed_bowl", threshold=edge_th, roi=_action_button_roi(screen), edge=True
                    )

            if bowl_match is not None:
                logger.info("牧场识别到【动物饥饿】(置信度 %.2f)，点击粮盆自动补粮。", bowl_match.score)
                bot.tap_match(bowl_match, wait_after=False)
                time.sleep(0.45)
                actions += 1

        return actions
