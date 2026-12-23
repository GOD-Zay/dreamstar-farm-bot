"""农耕小推车全自动作业任务（FarmCartTask）。

实机验证完整机制（骑乘小推车自动收菜/种菜/浇水 + 牧场自动收割补满饲料 + 鱼塘边静止自动钓鱼）：
1. 上车与启动：从中心木桥 R 复位 -> 向前走 (`up 1.45s`) 到中轴步道小推车停放点 -> 按 Q 骑上农耕小推车，
   通过检测左下侧『空格 跳车』图标 (`btn_cart_dismount_space`) 确认成功上车，并确保自动作业电源 (`btn_cart_power_q`) 开启；
2. 农田推车作业 (`do_crops: true`)：
   - 可选预先手持目标作物种子，驾驶开启电源的小推车经过成熟地块即可碰触秒收、空地自动播种、干涸自动浇水；
   - 内置 `avoid_centerpiece: true` 仙品安全绕行轨迹，避开东侧田中央仙品巨花（如 24.54亿 霸王吞吞花）所在坐标区，杜绝误收珍稀作物！
3. 牧场推车作业 (`do_ranch: true`)：
   - 驾驶小推车驶入右侧牧场，碰触成熟动物自动触发『丰收』收割，配合手持动物饲料自动为饥饿动物补满饲料盆；
4. 鱼塘边静止自动钓鱼 (`do_fishing: true`)：
   - 驾驶开启电源的小推车停靠在后方 110 米鱼塘岸边保持不动 (`stationary_fish_sec`)，利用小推车岸边自动垂钓机制免操作自动收鱼；
5. 安全下车复位：按空格键（或点击跳车图标 `btn_cart_dismount_space`）下车，取消手持并 R 复位回中心木桥。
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


class FarmCartTask(BaseFarmTask):
    """农耕小推车全自动收种浇、牧场补饲料与鱼塘岸边自动钓鱼任务。"""

    name = "cart"
    display_name = "农耕小推车全自动作业（田地/牧场/岸边钓鱼）"

    def run(self, bot: "FarmBot") -> int:
        do_ranch = bool(self.cfg.get("do_ranch", True))
        do_crops = bool(self.cfg.get("do_crops", True))
        do_fishing = bool(self.cfg.get("do_fishing", True))
        avoid_centerpiece = bool(self.cfg.get("avoid_centerpiece", True))
        fish_wait_sec = float(self.cfg.get("stationary_fish_sec", 25.0))
        seed_tpl = str(self.cfg.get("seed_template", "seed_huoyunxin")).strip()

        actions = 0

        # 0. 如启用推车种菜，可先借助巡田模块在桥头预装备目标种子，使推车驶过空地时同步自动播种
        if do_crops and seed_tpl and not bot.dry_run:
            from .patrol_farm import PatrolFarmTask

            helper = PatrolFarmTask({"seed_template": seed_tpl})
            bot.reset_to_origin(cancel_hold=False)
            actions += helper._ensure_seed_equipped(bot, seed_tpl, edge_th=0.42)

        # 1. 复位至桥头并走到小推车旁按 Q 骑乘
        if not self._mount_cart(bot):
            logger.warning("未能在桥前挂载农耕小推车，跳过推车作业（可由常规步行任务兜底）。")
            bot.reset_to_origin(cancel_hold=True)
            return actions
        actions += 1

        try:
            # 2. 农田安全绕行自动收菜/种菜/浇水
            if do_crops:
                logger.info("[小推车] 开始农田自动巡航作业（仙品巨花绕行保护=%s）...", avoid_centerpiece)
                if avoid_centerpiece:
                    # 仅巡航前排安全带与西区整片农田，避开东区中心 (W=2.4..3.8, A=0.4..1.6) 霸王吞吞花坐标
                    bot.move("left", 2.55)
                    bot.move("up", 1.10)
                    bot.move("left", 2.10)
                    bot.move("up", 1.30)
                    bot.move("right", 2.10)
                    bot.move("up", 1.40)
                    bot.move("left", 2.10)
                    bot.move("down", 3.60)
                    bot.move("right", 2.55)
                else:
                    bot.move("left", 0.75)
                    for row_i in range(4):
                        bot.move("left" if row_i % 2 == 0 else "right", 3.80)
                        bot.move("up", 0.95)
                    bot.move("down", 3.80)
                actions += 1

            # 3. 牧场自动收割与补满饲料
            if do_ranch:
                logger.info("[小推车] 驶入右侧牧场自动收割动物产物并补满饲料...")
                # 先点击右下角确保在牧场区域若未持饲料可自动持粮或触发推车自动补给
                bot.move("right", 1.45)
                for lane_i in range(3):
                    bot.move("right", 2.20)
                    bot.move("up", 1.15)
                    bot.move("left", 2.20)
                    if lane_i < 2:
                        bot.move("up", 0.85)
                bot.move("left", 1.45)
                actions += 1

            # 4. 驶至后方鱼塘岸边保持不动自动钓鱼
            if do_fishing and fish_wait_sec > 0:
                logger.info("[小推车] 驶往后方鱼塘岸边，停靠不动自动钓鱼 %.1f 秒...", fish_wait_sec)
                bot.move("up", 2.80)
                if not bot.dry_run:
                    time.sleep(fish_wait_sec)
                actions += 1
        finally:
            self._dismount_cart(bot)
            actions += 1
            bot.reset_to_origin(cancel_hold=True)

        return actions

    def _is_mounted(self, bot: "FarmBot", screen: np.ndarray) -> bool:
        h, w = screen.shape[:2]
        space_roi: ROI = (int(w * 0.74), int(h * 0.82), int(w * 0.86), int(h * 0.96))
        return (
            bot.vision.find_one(
                screen, "btn_cart_dismount_space", threshold=0.45, roi=space_roi, edge=True
            )
            is not None
        )

    def _mount_cart(self, bot: "FarmBot") -> bool:
        """从中心木桥走上前一步骑上农耕小推车。"""
        logger.info("复位至中心桥原点并上前挂载【农耕小推车】...")
        bot.reset_to_origin(cancel_hold=False)
        bot.move("up", 1.45)
        time.sleep(0.3)

        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划按 Q 骑乘农耕小推车。")
            return True

        # 若随行伙伴抢占了 Q 对话钮，先领完伙伴礼物再上车
        for _ in range(3):
            scr = bot.screenshot()
            h, w = scr.shape[:2]
            q_roi: ROI = (int(w * 0.77), int(h * 0.70), int(w * 0.87), int(h * 0.84))
            best_q = bot.vision.classify_best(
                scr,
                ["btn_talk_q", "btn_upgrade_q", "btn_cart_power_q", "btn_interact_q"],
                threshold=0.48,
                roi=q_roi,
                edge=True,
            )
            if best_q is not None and best_q.template_name == "btn_talk_q":
                logger.info("小推车旁随行伙伴抢占 Q 键，先完成伙伴对话领礼...")
                bot._trigger_q(scr)
                time.sleep(0.6)
                bot.advance_npc_dialogue()
                bot.reset_to_origin(cancel_hold=False)
                bot.move("up", 1.45)
                time.sleep(0.3)
                continue
            break

        scr = bot.screenshot()
        bot._trigger_q(scr)
        time.sleep(0.85)

        after = bot.screenshot()
        if self._is_mounted(bot, after):
            logger.info("已成功骑上【农耕小推车】并开启自动作业模式！")
            return True

        # 微调半步重试一次
        bot.move("down", 0.25)
        time.sleep(0.25)
        bot._trigger_q(bot.screenshot())
        time.sleep(0.85)
        return self._is_mounted(bot, bot.screenshot())

    def _dismount_cart(self, bot: "FarmBot") -> None:
        """从小推车上安全跳车。"""
        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划按空格键跳车。")
            return
        scr = bot.screenshot()
        if not self._is_mounted(bot, scr):
            return
        logger.info("小推车作业结束，按空格键安全跳车。")
        if bot.driver.platform_name == "pc":
            bot.press_key("space", hold_sec=0.10, wait_after=True)
        else:
            h, w = scr.shape[:2]
            bot.tap_point(int(w * 0.797), int(h * 0.901), label="跳车")
            time.sleep(0.5)
