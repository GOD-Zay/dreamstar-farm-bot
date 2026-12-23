"""牧场右侧栈道礼物标识（采购船宝箱）自动领取任务（RanchGiftTask）。

实机验证机制：
1. 优先使用中心木桥右侧的【发射器】（弹射装置）点击【码头区域】一键飞抵牧场右侧竹栈道（仅需 2.9s，省去绕牧场步行时间；若发射器不可用自动回退步行过竹拱桥路线）；
2. 沿竹栈道向前推进时，若码头访客 NPC（如吱吱船长）头顶带有对话/礼物提示且亮起 Q 对话钮 (`btn_talk_q`)，顺手对话领奖；
3. 抵达竹栈道尽头棕色宝箱（采购船宝箱）旁 (`up 2.45s -> right 0.45s`)，当宝箱可领取时右侧 E 圆钮亮起手托金币经验图标，点击 E 一键领取奖励并关闭奖励横幅，最后复位至中心木桥。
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


class RanchGiftTask(BaseFarmTask):
    """牧场右侧码头栈道礼物宝箱自动弹射前往与领取任务。"""

    name = "ranch_gift"
    display_name = "牧场右侧栈道礼物领取（弹射直达）"

    def run(self, bot: "FarmBot") -> int:
        navigate = bool(self.cfg.get("navigate_from_origin", True))
        use_catapult = bool(self.cfg.get("use_launcher", True))
        talk_dock_npc = bool(self.cfg.get("talk_dock_npc", True))
        actions = 0

        if navigate:
            launched = False
            if use_catapult:
                logger.info("使用桥右【弹射装置】快速飞往牧场右侧码头区域...")
                launched = bot.use_launcher("dock")
                if launched:
                    actions += 1

            if not launched:
                logger.info("采用步行路线穿过牧场右侧竹拱桥前往码头栈道...")
                bot.reset_to_origin(cancel_hold=True)
                bot.move("up", 1.45)
                bot.move("right", 1.25)
                bot.move("up", 4.65)
                bot.move("right", 3.35)
                time.sleep(0.4)

            # 1. 栈道中段检查码头 NPC（如吱吱船长）是否有对话礼物
            bot.move("up", 1.45)
            time.sleep(0.3)
            if talk_dock_npc and not bot.dry_run:
                scr_mid = bot.screenshot()
                h, w = scr_mid.shape[:2]
                q_roi: ROI = (int(w * 0.76), int(h * 0.69), int(w * 0.88), int(h * 0.85))
                if bot.vision.find_one(scr_mid, "btn_talk_q", threshold=0.74, roi=q_roi) is not None:
                    logger.info("码头栈道检测到访客 NPC 可对话，顺手对话领奖...")
                    bot._trigger_q(scr_mid)
                    time.sleep(0.65)
                    actions += bot.advance_npc_dialogue()

            # 2. 继续走到栈道尽头棕色礼物宝箱旁
            bot.move("up", 1.05)
            bot.move("right", 0.45)
            time.sleep(0.45)

        screen = bot.screenshot()
        h, w = screen.shape[:2]
        e_roi: ROI = (int(w * 0.83), int(h * 0.62), int(w * 0.96), int(h * 0.79))

        # 采购船宝箱与水族箱均为手托奖励 E 圆钮（支持边缘匹配 + 高亮白环双重识别）
        e_match = bot.vision.find_one(
            screen, "btn_aquarium_collect_e", threshold=0.38, roi=e_roi, edge=True
        )
        e_patch = screen[int(h * 0.655) : int(h * 0.760), int(w * 0.860) : int(w * 0.920)]
        e_bright = float(np.mean(np.all(e_patch > 225, axis=2))) if e_patch.size > 0 else 0.0

        if e_match is not None or e_bright > 0.06:
            logger.info("识别到牧场右侧栈道【礼物宝箱可领取】(E亮起=%.3f)，点击领取奖励！", e_bright)
            bot.trigger_e(screen)
            actions += 1
            time.sleep(0.95)
            bot.clear_ui_and_rewards(max_attempts=4)
        else:
            logger.info("牧场右侧栈道宝箱当前仍在采购冷却中，暂无可领奖励。")

        if navigate:
            bot.reset_to_origin(cancel_hold=False)
        return actions
