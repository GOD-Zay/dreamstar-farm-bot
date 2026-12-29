"""鱼塘全自动钓鱼与钓空自动撒饵任务（FishingTask）。

实机验证完整闭环机制（110米鱼塘 / T 字木栈道钓鱼台）：
1. 精准登台与防退步：从中心木桥复位后登上后方 T 字木栈道水沿，先清除残留手持物（防种子袋遮挡），
   钓鱼全程严禁向后退步（防止累计后移脱离 T 字台导致提前中断，确保满塘 32/32 全部钓完）；
2. 三态鱼塘信息卡像素识别（`_classify_pond_card`）：
   - `fishable`（可钓态）：左上角长白卡显示鱼饵与『可钓次数 X/32』，右下角显示鱼竿 (`action_fish`)；
   - `empty`（0/32 空塘态）：左上角短白卡显示『60级 鱼塘』蓝色水面菱形图标，右下角切换为水产剪贴板 (`action_fish_bait_panel`)；
   - `maturing`（已撒饵成熟等待态）：左上角长白卡显示『明天XX:XX成熟』且下方带亮黄色清理扫帚按钮，自动跳过防重撒；
3. 咬钩秒收与钓空自动撒饵（`auto_scatter_bait: true`）：
   - 25 FPS 高频监测右下角金黄咬钩模板 (`action_fish_bite`) 命中瞬间立即提竿，按实际钓获数循环直至 `0/32` 全塘钓空；
   - 检测到 `empty` 空塘状态后，自动点击水产面板按钮 (`action_fish_bait_panel`) -> 可选切换鱼饵槽位 ->
     点击亮黄色【选择】(`plant_confirm`) -> 自动确认昂贵鱼饵提示框 (`popup_confirm`) ->
     手持鱼饵袋向鱼塘投撒鱼饵 -> 清理手持物完成补饵闭环。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Optional, Tuple

import numpy as np

from core.vision import ROI
from .base import BaseFarmTask, _is_yellow_button

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


def _action_roi(screen: np.ndarray) -> ROI:
    h, w = screen.shape[:2]
    return (int(w * 0.80), int(h * 0.70), w, h)


def _cancel_roi(screen: np.ndarray) -> ROI:
    h, w = screen.shape[:2]
    return (int(w * 0.84), int(h * 0.64), w, int(h * 0.88))


class FishingTask(BaseFarmTask):
    """星宝农场 110 米鱼塘全自动清塘钓鱼与钓空自动撒饵任务。"""

    name = "fishing"
    display_name = "鱼塘全自动钓鱼（咬钩秒收 + 钓空自动撒饵）"

    @staticmethod
    def _classify_pond_card(screen: np.ndarray) -> str:
        """通过左上角鱼塘状态白卡区分空鱼塘 (`empty`)、已撒饵成熟中 (`maturing`) 与可钓/其他白卡 (`fishable_or_other`)。"""
        h, w = screen.shape[:2]
        upper = screen[int(h * 0.20) : int(h * 0.34), int(w * 0.02) : int(w * 0.10)]
        lower = screen[int(h * 0.365) : int(h * 0.390), int(w * 0.02) : int(w * 0.10)]
        broom = screen[int(h * 0.395) : int(h * 0.436), int(w * 0.038) : int(w * 0.088)]
        water_icon = screen[int(h * 0.255) : int(h * 0.330), int(w * 0.025) : int(w * 0.095)]
        if upper.size == 0 or lower.size == 0 or broom.size == 0 or water_icon.size == 0:
            return "none"

        up_white = float(np.mean((upper[:, :, 0] > 195) & (upper[:, :, 1] > 195) & (upper[:, :, 2] > 195)))
        if up_white < 0.35:
            return "none"

        br_yellow = float(np.mean((broom[:, :, 2] > 190) & (broom[:, :, 1] > 175) & (broom[:, :, 0] < 120)))
        if br_yellow > 0.30:
            return "maturing"

        lo_white = float(np.mean((lower[:, :, 0] > 195) & (lower[:, :, 1] > 195) & (lower[:, :, 2] > 195)))
        blue_diamond = float(
            np.mean(
                (water_icon[:, :, 0].astype(np.int32) - water_icon[:, :, 2].astype(np.int32) > 45)
                & (water_icon[:, :, 0] > 170)
            )
        )
        if lo_white < 0.20 and blue_diamond > 0.20:
            return "empty"

        return "fishable_or_other"

    def run(self, bot: "FarmBot") -> int:
        max_catches = int(self.cfg.get("max_catches", 35))
        bite_timeout_sec = float(self.cfg.get("bite_timeout_sec", 13.5))
        edge_th = float(self.cfg.get("edge_threshold", 0.40))
        bite_th = float(self.cfg.get("bite_threshold", 0.58))
        cooldown_sec = float(self.cfg.get("post_catch_cooldown_sec", 8.2))
        auto_scatter_bait = bool(self.cfg.get("auto_scatter_bait", True))
        bait_slot = int(self.cfg.get("bait_slot", 0))
        navigate = bool(self.cfg.get("navigate_from_origin", True))

        if navigate:
            logger.info("复位至中心桥原点并前往后方 T 字木栈道钓鱼台...")
            bot.reset_to_origin(cancel_hold=True)
            bot.move("left", 2.55)
            bot.move("up", 6.48)
            bot.move("right", 2.00)
            bot.sleep(0.35)
            if not bot.dry_run:
                # 清除桥头被导航标遮挡而残留的种子袋/配方手持，防止把种子袋误判为鱼饵
                bot.cancel_held_item()
                # 踏上 T 字钓鱼台水沿（既能检测可钓鱼竿，也能触发左上角空鱼塘/成熟倒计时白卡）
                for d_dir, d_sec in (("right", 0.50), ("up", 0.30)):
                    scr_chk = bot.screenshot()
                    has_rod = (
                        bot.vision.find_one(
                            scr_chk, "action_fish", threshold=edge_th, roi=_action_roi(scr_chk), edge=True
                        )
                        is not None
                    )
                    p_state = self._classify_pond_card(scr_chk)
                    if has_rod or p_state in ("empty", "maturing"):
                        break
                    bot.move(d_dir, d_sec)
                    time.sleep(0.30)

        actions = 0
        # 最多支持 2 轮（例如撒入即熟鱼饵后当场开钓；普通定时成熟鱼饵撒饵后进入 maturing 自动结束）
        for cycle_idx in range(2):
            catches = self._fish_until_depleted(
                bot=bot,
                max_catches=max_catches - actions,
                bite_timeout_sec=bite_timeout_sec,
                edge_th=edge_th,
                bite_th=bite_th,
                cooldown_sec=cooldown_sec,
            )
            actions += catches
            if bot.dry_run or bot.should_stop or not auto_scatter_bait:
                break
            if actions >= max_catches and cycle_idx > 0:
                break

            scattered = self._auto_scatter_bait(bot, edge_th=edge_th, bait_slot=bait_slot)
            actions += scattered
            if scattered == 0:
                break

            # 检查撒饵后是否为立即可钓状态；若进入成熟倒计时（maturing）则正常结束本轮
            scr_after = bot.screenshot()
            if (
                bot.vision.find_one(scr_after, "action_fish", threshold=edge_th, roi=_action_roi(scr_after), edge=True)
                is None
            ):
                break

        if navigate:
            bot.reset_to_origin(cancel_hold=True)
        return actions

    def _fish_until_depleted(
        self,
        bot: "FarmBot",
        max_catches: int,
        bite_timeout_sec: float,
        edge_th: float,
        bite_th: float,
        cooldown_sec: float,
    ) -> int:
        """在 T 字钓鱼台原地连续抛竿收鱼，不后退半步，直至钓满配额或鱼塘 0/32 钓空。"""
        if max_catches <= 0:
            return 0

        catches = 0
        consecutive_misses = 0
        cast_attempts = 0
        max_attempts = max(max_catches * 2 + 4, 8)
        nudged_forward = False

        while catches < max_catches and cast_attempts < max_attempts:
            if bot.should_stop:
                break

            scr_now = bot.screenshot()
            pond_state = self._classify_pond_card(scr_now)
            if pond_state == "maturing":
                logger.info("[鱼塘] 当前鱼塘已撒饵且处于成熟倒计时阶段，等待成熟后再来垂钓。")
                break
            if pond_state == "empty":
                logger.info("[鱼塘] 检测到鱼塘可钓次数已全部耗尽 (0/32 空鱼塘状态)！")
                break

            cast_pt = self._wait_ready_to_cast(bot, edge_th, timeout_sec=3.2)
            if cast_pt is None:
                scr_re = bot.screenshot()
                re_state = self._classify_pond_card(scr_re)
                if re_state in ("empty", "maturing"):
                    logger.info("[鱼塘] 鱼塘已进入 %s 状态，结束抛竿循环。", re_state)
                    break
                if not bot.dry_run and not nudged_forward:
                    nudged_forward = True
                    bot.move("up", 0.25)
                    time.sleep(0.30)
                    cast_pt = self._wait_ready_to_cast(bot, edge_th, timeout_sec=2.0)
                if cast_pt is None:
                    logger.info("[鱼塘] 未检测到可用鱼竿按钮（可钓次数已钓空），结束抛竿。")
                    break

            tx, ty = cast_pt
            if bot.dry_run:
                logger.info("[模拟运行 DRY-RUN] 检测到可抛竿状态，计划自动抛竿并在钓空后自动撒饵。")
                return 1

            cast_attempts += 1
            logger.info("[钓鱼 收获 %d/%d · 第 %d 竿] 点击抛竿入水，监测咬钩信号...", catches, max_catches, cast_attempts)
            bot.tap_point(tx, ty, label="抛竿")
            time.sleep(0.75)

            deadline = time.monotonic() + bite_timeout_sec
            caught = False
            while time.monotonic() < deadline:
                if bot.should_stop:
                    break
                frame = bot.screenshot()
                bite = bot.vision.find_one(
                    frame, "action_fish_bite", threshold=bite_th, roi=_action_roi(frame), edge=True
                )
                if bite is not None:
                    bot.tap_point(tx, ty, label="咬钩提竿")
                    catches += 1
                    caught = True
                    consecutive_misses = 0
                    logger.info(
                        "[钓鱼 收获 %d/%d] 咬钩命中 (边缘置信度 %.2f)，立即提竿！等待 %.1fs 收鱼动画...",
                        catches,
                        max_catches,
                        bite.score,
                        cooldown_sec,
                    )
                    # 原地等待举鱼展示动画彻底结束，切勿向后退步以免脱离 T 字钓鱼台
                    time.sleep(cooldown_sec)
                    break
                time.sleep(0.04)

            if not caught:
                consecutive_misses += 1
                logger.warning("[钓鱼] 第 %d 竿等待咬钩超时（连续未中 %d/4）。", cast_attempts, consecutive_misses)
                time.sleep(0.8)
                if consecutive_misses >= 4:
                    logger.info("[鱼塘] 连续 4 次未检测到咬钩，安全结束本轮抛竿。")
                    break

        return catches

    def _auto_scatter_bait(self, bot: "FarmBot", edge_th: float, bait_slot: int = 0) -> int:
        """当鱼塘处于 0/32 空塘状态时，自动打开『养殖列表 -> 水产』选饵并向鱼塘投撒新鱼饵。"""
        scr = bot.screenshot()
        h, w = scr.shape[:2]
        pond_state = self._classify_pond_card(scr)
        if pond_state == "maturing":
            logger.info("[鱼塘 · 自动撒饵] 检测到鱼塘已撒过鱼饵（处于等待成熟期），跳过重复撒饵。")
            return 0

        has_rod = (
            bot.vision.find_one(scr, "action_fish", threshold=edge_th, roi=_action_roi(scr), edge=True) is not None
        )
        if has_rod:
            return 0

        bait_btn = bot.vision.find_one(
            scr, "action_fish_bait_panel", threshold=min(edge_th, 0.42), roi=_action_roi(scr), edge=True
        )
        if pond_state != "empty" and bait_btn is None:
            return 0

        logger.info("[鱼塘 · 自动撒饵] 检测到 0/32 空鱼塘，打开『养殖列表 -> 水产』准备自动撒饵...")
        if bait_btn is not None:
            bot.tap_match(bait_btn, wait_after=False)
        else:
            bot.tap_point(int(w * 0.90), int(h * 0.87), label="打开水产鱼饵面板")
        time.sleep(1.0)

        scr_panel = bot.screenshot()
        # 可选：按配置显式点选第 1~4 档鱼饵槽位（0 表示沿用玩家当前面板默认选中的鱼饵）
        if bait_slot in (1, 2, 3, 4):
            slot_x_ratios = (0.708, 0.767, 0.826, 0.885)
            bot.tap_point(
                int(w * slot_x_ratios[bait_slot - 1]),
                int(h * 0.548),
                label=f"选择第{bait_slot}档鱼饵",
            )
            time.sleep(0.40)
            scr_panel = bot.screenshot()

        sel_roi: ROI = (int(w * 0.65), int(h * 0.70), int(w * 0.96), int(h * 0.92))
        sel_btn = bot.vision.find_one(scr_panel, "plant_confirm", threshold=0.72, roi=sel_roi)
        if sel_btn is None or not _is_yellow_button(scr_panel, sel_btn):
            logger.warning("[鱼塘 · 自动撒饵] 未在『水产』面板检测到亮黄色【选择】按钮，安全关闭面板。")
            bot.close_modals()
            return 0

        logger.info("[鱼塘 · 自动撒饵] 点击【选择】(置信度 %.2f) 取出鱼饵袋...", sel_btn.score)
        bot.tap_match(sel_btn, wait_after=False)
        time.sleep(0.85)

        # 处理高级/昂贵鱼饵弹出的『价格非常昂贵...』二次确认框
        confirm_roi: ROI = (int(w * 0.35), int(h * 0.45), int(w * 0.72), int(h * 0.76))
        scr_warn = bot.screenshot()
        warn_confirm = bot.vision.find_one(scr_warn, "popup_confirm", threshold=0.72, roi=confirm_roi)
        if warn_confirm is not None and _is_yellow_button(scr_warn, warn_confirm):
            logger.info("[鱼塘 · 自动撒饵] 确认高级鱼饵使用提示弹窗【确定】。")
            bot.tap_match(warn_confirm, wait_after=False)
            time.sleep(0.95)

        scr_hold = bot.screenshot()
        hold_cancel = bot.vision.find_one(scr_hold, "cancel_hold", threshold=0.72, roi=_cancel_roi(scr_hold))
        if hold_cancel is None:
            logger.warning("[鱼塘 · 自动撒饵] 未检测到手持鱼饵袋状态，取消本次撒饵。")
            bot.close_modals()
            return 0

        logger.info("[鱼塘 · 自动撒饵] 已手持鱼饵袋，向鱼塘投撒鱼饵！")
        bot.tap_point(int(w * 0.90), int(h * 0.87), label="撒饵入塘")
        time.sleep(1.15)

        scr_after_throw = bot.screenshot()
        throw_confirm = bot.vision.find_one(scr_after_throw, "popup_confirm", threshold=0.72, roi=confirm_roi)
        if throw_confirm is not None and _is_yellow_button(scr_after_throw, throw_confirm):
            bot.tap_match(throw_confirm, wait_after=False)
            time.sleep(1.20)

        bot.cancel_held_item()
        bot.close_modals()
        time.sleep(0.45)

        final_state = self._classify_pond_card(bot.screenshot())
        if final_state == "maturing":
            logger.info("[鱼塘 · 自动撒饵] 撒饵成功 ✔！鱼塘已进入成熟倒计时，成熟后将自动开钓。")
        else:
            logger.info("[鱼塘 · 自动撒饵] 已完成鱼饵投撒动作 (当前鱼塘卡片状态=%s)。", final_state)
        return 1

    @staticmethod
    def _wait_ready_to_cast(
        bot: "FarmBot", edge_th: float, timeout_sec: float = 3.2
    ) -> Optional[Tuple[int, int]]:
        """等待处于可抛竿状态：鱼竿图标 (action_fish) 或手持鱼饵准备态 (cancel_hold)。"""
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
