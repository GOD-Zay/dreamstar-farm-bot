"""鱼塘全自动钓鱼任务（FishingTask）。

实测完整闭环机制（110米鱼塘 / 木栈道钓鱼台）：
1. 首竿：走上木栈道钓鱼台识别到鱼竿按钮 (action_fish)，单击直接抛入第 1 竿；
2. 续竿：第 1 条鱼收竿后，右下角自动保持在「手持鱼饵袋」状态（右上角带蓝色取消按钮 cancel_hold），
   此后每一竿只需对主按钮执行 **单次点击** 即可直接抛竿（切勿双次点击，否则第二下会提前空提）；
3. 提竿：高频轮询（25 FPS）监测右下角金黄咬钩模板 (action_fish_bite，边缘置信度 0.87~0.91)，
   命中瞬间立即单击提竿，等待收鱼冷却（约 3.6s，直至 cancel_hold 恢复显示）后继续下一竿，直至全塘钓空。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Optional, Tuple

import numpy as np

from core.vision import ROI
from .base import BaseFarmTask

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


def _action_roi(screen: np.ndarray) -> ROI:
    h, w = screen.shape[:2]
    return (int(w * 0.80), int(h * 0.70), w, h)


def _cancel_roi(screen: np.ndarray) -> ROI:
    h, w = screen.shape[:2]
    return (int(w * 0.85), int(h * 0.65), w, int(h * 0.88))


class FishingTask(BaseFarmTask):
    """星宝农场鱼塘全自动抛竿与咬钩秒收任务。"""

    name = "fishing"
    display_name = "鱼塘全自动钓鱼"

    def run(self, bot: "FarmBot") -> int:
        max_catches = int(self.cfg.get("max_catches", 35))
        bite_timeout_sec = float(self.cfg.get("bite_timeout_sec", 12.5))
        edge_th = float(self.cfg.get("edge_threshold", 0.40))
        bite_th = float(self.cfg.get("bite_threshold", 0.58))
        cooldown_sec = float(self.cfg.get("post_catch_cooldown_sec", 5.4))
        navigate = bool(self.cfg.get("navigate_from_origin", True))

        if navigate:
            logger.info("复位至中心桥原点并前往后方木栈道钓鱼台...")
            bot.reset_to_origin(cancel_hold=True)
            bot.move("left", 2.55)
            bot.move("up", 6.48)
            bot.move("right", 2.00)
            bot.sleep(0.45)
            if not bot.dry_run:
                # 在钓鱼台清除桥头被导航标遮挡而残留的种子袋/配方手持，防止把种子袋误判为鱼饵
                bot.cancel_held_item()
                # 若首点未出现鱼竿图标，微调靠近水沿探查可钓鱼点位
                for d_dir, d_sec in (("up", 0.30), ("right", 0.50)):
                    scr_chk = bot.screenshot()
                    if bot.vision.find_one(scr_chk, "action_fish", threshold=edge_th, roi=_action_roi(scr_chk), edge=True) is not None:
                        break
                    bot.move(d_dir, d_sec)
                    time.sleep(0.30)

        catches = 0
        consecutive_misses = 0

        for attempt in range(1, max_catches + 1):
            if bot.should_stop:
                break
            cast_pt = self._wait_ready_to_cast(bot, edge_th, timeout_sec=4.0)
            if cast_pt is None:
                logger.info("鱼塘已无可用鱼竿/鱼饵状态（可钓次数已全部钓空），结束钓鱼。")
                break

            tx, ty = cast_pt
            if bot.dry_run:
                logger.info("[模拟运行 DRY-RUN] 检测到可抛竿状态，计划自动抛竿。")
                return 1

            # 若刚刚做过移动（如防落水微退），首次点击会先举竿进入持饵准备态 (出现 cancel_hold)，需再单击一次才正式抛竿入水
            cur_scr = bot.screenshot()
            if bot.vision.find_one(cur_scr, "cancel_hold", threshold=0.76, roi=_cancel_roi(cur_scr)) is None:
                bot.tap_point(tx, ty, label="举竿准备")
                time.sleep(1.10)
                after_equip = bot.screenshot()
                if bot.vision.find_one(after_equip, "cancel_hold", threshold=0.72, roi=_cancel_roi(after_equip)) is not None:
                    logger.info("[钓鱼 %d/%d] 已进入持饵准备态，单击正式抛竿...", attempt, max_catches)
                    bot.tap_point(tx, ty, label="抛竿")
                else:
                    logger.info("[钓鱼 %d/%d] 单击直接抛竿入水...", attempt, max_catches)
            else:
                logger.info("[钓鱼 %d/%d] 单击抛竿入水，监测咬钩信号...", attempt, max_catches)
                bot.tap_point(tx, ty, label="抛竿")
            time.sleep(0.75)

            deadline = time.monotonic() + bite_timeout_sec
            caught = False
            while time.monotonic() < deadline:
                frame = bot.screenshot()
                bite = bot.vision.find_one(
                    frame, "action_fish_bite", threshold=bite_th, roi=_action_roi(frame), edge=True
                )
                if bite is not None:
                    logger.info(
                        "[钓鱼 %d/%d] 咬钩命中 (边缘置信度 %.2f)，立即提竿！",
                        attempt,
                        max_catches,
                        bite.score,
                    )
                    bot.tap_point(tx, ty, label="咬钩提竿")
                    catches += 1
                    caught = True
                    consecutive_misses = 0
                    # 收鱼举鱼展示动画持续约 5.0 秒（期间移动与抛竿输入均无效），等待动画彻底结束后微退一步保持在栈道上
                    time.sleep(cooldown_sec)
                    bot.move("down", 0.15, wait_after=False)
                    time.sleep(0.30)
                    break
                time.sleep(0.04)

            if not caught:
                consecutive_misses += 1
                logger.warning("[钓鱼 %d/%d] 等待咬钩超时。", attempt, max_catches)
                time.sleep(1.0)
                if consecutive_misses >= 2:
                    logger.info("连续 2 次未咬钩，结束钓鱼。")
                    break

        if navigate:
            bot.reset_to_origin(cancel_hold=True)
        return catches

    @staticmethod
    def _wait_ready_to_cast(
        bot: "FarmBot", edge_th: float, timeout_sec: float = 4.0
    ) -> Optional[Tuple[int, int]]:
        """等待处于可抛竿状态：首次为鱼竿图标 (action_fish)，续竿为手持鱼饵态 (cancel_hold 出现)。"""
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            screen = bot.screenshot()
            h, w = screen.shape[:2]
            fish_btn = bot.vision.find_one(
                screen, "action_fish", threshold=edge_th, roi=_action_roi(screen), edge=True
            )
            if fish_btn is not None:
                return (fish_btn.x, fish_btn.y)

            cancel_btn = bot.vision.find_one(
                screen, "cancel_hold", threshold=0.76, roi=_cancel_roi(screen)
            )
            if cancel_btn is not None:
                return (int(w * 0.90), int(h * 0.87))

            time.sleep(0.18)
        return None
