"""田地与牧场中间的宠物小屋自动喂食任务（PetFeedTask）。

实机验证机制：
1. 从中心木桥 R 复位 -> 沿农田与牧场之间的步道对准蓝鲸宠物小屋绿色木栈道南口 (`up 1.45s -> right 0.95s -> up 1.85s -> left 0.28s`)，
   随后笔直登上木栈道顶端的双宠食盆区 (`up 2.45s -> left 0.22s`)；
2. 当宠物（如小三花 / 守护犬天明）处于『饥饿中...』时，右下角主交互圆钮显示粮盆图标 (`action_feed_bowl`)；
3. 支持同屋双宠物连续投喂：投喂第 1 只后微移半步复核第 2 个食盆，确保全部饥饿宠物均喂饱后复位至中心木桥。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from .base import BaseFarmTask, _action_button_roi, _info_card_roi

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class PetFeedTask(BaseFarmTask):
    """田地与牧场中间宠物自动喂食任务（支持双宠物连续投喂）。"""

    name = "pet"
    display_name = "农场宠物自动喂食"

    def run(self, bot: "FarmBot") -> int:
        navigate = bool(self.cfg.get("navigate_from_origin", True))
        edge_th = float(self.cfg.get("edge_threshold", 0.38))
        actions = 0

        if navigate:
            logger.info("复位至中心桥原点并登上农田与牧场中间的【宠物小屋】木栈道...")
            bot.reset_to_origin(cancel_hold=True)
            bot.move("up", 1.45)
            bot.move("right", 0.95)
            bot.move("up", 1.85)
            bot.move("left", 0.28)
            bot.move("up", 2.45)
            bot.move("left", 0.22)
            time.sleep(0.45)

        if not navigate:
            actions += self._try_feed_at_spot(bot, edge_th)
            return actions

        # 依次检查栈道顶端两个相邻宠物食盆位（兼容单宠与猫狗双宠同住）
        probe_steps = ((None, 0.0), ("down", 0.28), ("up", 0.32))
        for direction, dur in probe_steps:
            if bot.should_stop:
                break
            if direction is not None:
                bot.move(direction, dur)
                time.sleep(0.35)
            fed = self._try_feed_at_spot(bot, edge_th)
            actions += fed
            if bot.dry_run and actions > 0:
                break

        if actions == 0:
            logger.info("宠物当前饱食度良好，无需喂食。")

        if navigate:
            bot.reset_to_origin(cancel_hold=True)
        return actions

    @staticmethod
    def _try_feed_at_spot(bot: "FarmBot", edge_th: float) -> int:
        screen = bot.screenshot()
        act_roi = _action_button_roi(screen)
        card_roi = _info_card_roi(screen)

        bowl = bot.vision.find_one(
            screen, "action_feed_bowl", threshold=edge_th, roi=act_roi, edge=True
        )
        hungry_card = bot.vision.find_one(
            screen, "card_hungry", threshold=0.72, roi=card_roi
        )

        if bowl is not None:
            logger.info("识别到宠物处于饥饿状态 (粮盆置信度 %.2f)，点击投喂宠物！", bowl.score)
            bot.tap_match(bowl, wait_after=False)
            if not bot.dry_run:
                time.sleep(0.95)
            return 1
        if hungry_card is not None:
            h, w = screen.shape[:2]
            logger.info("识别到宠物饥饿状态卡片，点击主按钮投喂宠物！")
            bot.tap_point(int(w * 0.90), int(h * 0.87), label="投喂宠物")
            if not bot.dry_run:
                time.sleep(0.95)
            return 1
        return 0
