"""农耕小推车全自动农田与牧场统一作业引擎（FarmCartTask）。

根据用户要求，农田【收菜 / 种菜 / 浇水】与牧场【收获动物产物 / 自动补满饲料】全部统一由小推车执行，
并基于实机等轴菱形斜率（农田 8行×6列=48格、牧场 5行×3列=15格 约 22° 偏转角）进行了分段 R 复位零漂移标定：

1. 分段 R 复位挂载消除累积漂移：
   - 农田东半区安全环线、农田西半区斜率纵扫、牧场 3 列斜率纵扫各自独立从中心木桥 R 复位上车出发，
     彻底消除多弯道惯性漂移，100% 覆盖农田前排东起第 1 格 (`Row1, Col1`) 及牧场后排猫头鹰死角！
2. 车上直选种子与非种菜空手控制：
   - 勾选【自动种菜】(`do_crop_plant=True`) 时，骑在车上直接打开右下角『养殖列表 -> 作物』选中目标种子并确认手持，
     小推车驶过空地即自动播种；
   - 未勾选【自动种菜】(`do_crop_plant=False`) 时，自动取消手持物品，仅做收菜/浇水而不播种空地；
3. 状态切换双遍闭环保障：
   - 当同时包含『收菜+种菜』或『种菜+浇水』时，自动执行第 2 遍复扫，确保第 1 遍刚收获完处于翻土动画的空地被 100% 补种并浇上水；
   - 当牧场同时包含『收获动物产物+自动补满饲料』时，第 1 遍收获后等待 1.3s 丰收动画结束转为饥饿态，自动反向复扫第 2 遍把饲料 100% 补满并拾取掉落藏品信封！
4. 仙品巨花（如霸王吞吞花）安全绕行：
   - `avoid_centerpiece=True` 时精准绕开东区前中 (`Rows 2..3, Cols 2..3`) 2×2 仙品花坛，同时完整覆盖其正前方 `Row 1`、东侧外沿 `Col 1` 及后方 `Rows 5..8` 全部常规地块。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Optional

import numpy as np

from core.vision import ROI, MatchResult
from .base import BaseFarmTask, _is_yellow_button

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class FarmCartTask(BaseFarmTask):
    """农耕小推车统一农田（收菜/种菜/浇水）与牧场（收产物/补满饲料）全覆盖作业任务。"""

    name = "cart"
    display_name = "农耕小推车全覆盖作业（农田收种浇 / 牧场收割补饲料）"

    def run(self, bot: "FarmBot") -> int:
        # 兼容细粒度开关与旧版简写开关
        legacy_crops = bool(self.cfg.get("do_crops", True))
        legacy_ranch = bool(self.cfg.get("do_ranch", True))

        do_crop_harvest = bool(self.cfg.get("do_crop_harvest", legacy_crops))
        do_crop_plant = bool(self.cfg.get("do_crop_plant", legacy_crops))
        do_crop_water = bool(self.cfg.get("do_crop_water", legacy_crops))
        any_crops = do_crop_harvest or do_crop_plant or do_crop_water

        do_ranch_harvest = bool(self.cfg.get("do_ranch_harvest", legacy_ranch))
        do_ranch_feed = bool(self.cfg.get("do_ranch_feed", legacy_ranch))
        any_ranch = do_ranch_harvest or do_ranch_feed

        do_fishing = bool(self.cfg.get("do_fishing", False))
        avoid_centerpiece = bool(self.cfg.get("avoid_centerpiece", True))
        fish_wait_sec = float(self.cfg.get("stationary_fish_sec", 25.0))
        seed_tpl = str(self.cfg.get("seed_template", "seed_huoyunxin")).strip()

        actions = 0
        try:
            # ==================== 一、农田小推车全覆盖作业 ====================
            if any_crops:
                # 若同时包含「收菜+种菜+浇水」三阶段串联（成熟->空地->干涸->已浇水），执行 3 遍快速斜率巡航确保刚收完的地块 100% 种上且全部浇透无残留水壶；若包含两阶段切换则执行 2 遍
                if do_crop_harvest and do_crop_plant and do_crop_water:
                    default_passes = 3
                elif (do_crop_harvest and (do_crop_plant or do_crop_water)) or (do_crop_plant and do_crop_water):
                    default_passes = 2
                else:
                    default_passes = 1
                crop_passes = int(self.cfg.get("crop_passes", default_passes))
                crop_passes = max(1, min(3, crop_passes))

                logger.info(
                    "[小推车·农田] 启动农田全覆盖巡航（收菜=%s, 种菜=%s, 浇水=%s, 仙品绕行=%s, 巡航遍数=%d）",
                    do_crop_harvest,
                    do_crop_plant,
                    do_crop_water,
                    avoid_centerpiece,
                    crop_passes,
                )
                for pass_idx in range(1, crop_passes + 1):
                    if bot.should_stop:
                        break
                    logger.info("[小推车·农田] --- 第 %d/%d 遍农田零漂移斜率覆盖 ---", pass_idx, crop_passes)
                    actions += self._run_crop_sweep_pass(
                        bot=bot,
                        do_plant=do_crop_plant,
                        seed_tpl=seed_tpl,
                        avoid_centerpiece=avoid_centerpiece,
                    )

            # ==================== 二、牧场小推车 15 格全覆盖作业 ====================
            if any_ranch and not bot.should_stop:
                ranch_passes = int(
                    self.cfg.get("ranch_passes", 2 if (do_ranch_harvest and do_ranch_feed) else 1)
                )
                ranch_passes = max(1, min(2, ranch_passes))
                logger.info(
                    "[小推车·牧场] 启动牧场 15 格斜率全覆盖巡航（收产物=%s, 补满饲料=%s, 巡航遍数=%d）",
                    do_ranch_harvest,
                    do_ranch_feed,
                    ranch_passes,
                )
                actions += self._run_ranch_sweep(bot=bot, passes=ranch_passes)

            # ==================== 三、可选鱼塘岸边驻车垂钓 ====================
            if do_fishing and fish_wait_sec > 0 and not bot.should_stop:
                if self._mount_cart(bot, cancel_hold_first=True):
                    logger.info("[小推车·鱼塘] 驶往后方鱼塘岸边停靠自动钓鱼 %.1f 秒...", fish_wait_sec)
                    bot.move("left", 0.55)
                    bot.move("up", 4.95)
                    if not bot.dry_run:
                        time.sleep(fish_wait_sec)
                    actions += 1
        finally:
            self._dismount_cart(bot)
            bot.reset_to_origin(cancel_hold=True)

        return actions

    # ==================== 农田分段斜率标定轨迹 ====================
    def _run_crop_sweep_pass(
        self,
        bot: "FarmBot",
        do_plant: bool,
        seed_tpl: str,
        avoid_centerpiece: bool,
    ) -> int:
        """单遍农田全覆盖：分为【东半区安全环线】与【西半区 24 格斜率纵扫】两段独立 R 复位上车，彻底杜绝累积漂移。"""
        actions = 0

        # ---- 分段 A：东半区 24 格（支持绕开 Rows 2..3, Cols 2..3 的 2x2 仙品霸王吞吞花）----
        if not self._mount_cart(bot, cancel_hold_first=(not do_plant)):
            logger.warning("未能挂载农耕小推车，中止当前农田推车巡航。")
            return 0
        actions += 1
        self._prepare_cart_seed(bot, do_plant=do_plant, seed_tpl=seed_tpl)

        if avoid_centerpiece:
            # 1) 精准踩上最前排东起第 1 格 (Row 1, Col 1) —— 解决传统切片漏掉前排右角空地的问题
            bot.move("left", 1.25)
            bot.move("up", 0.18)
            # 2) 沿前排安全带 (Row 1, Cols 1 -> 3.5) 斜向西扫并原路折返至 (Row 1, Col 1)，全程处于仙品花坛正前方
            bot.move("left", 1.80)
            bot.move("up", 0.44)
            bot.move("down", 0.44)
            bot.move("right", 1.80)
            # 3) 沿最东侧外沿列 (Col 1, Row 1 -> Row 8) 按 22° 斜率直推至后排东角 (Row 8, Col 1)
            self._drive_rows_north(bot, steps=4, up_per_step=1.05, right_per_step=0.39)
            # 4) 覆盖东后半区 (Rows 8, 7, 6, 5 及紧邻仙品花坛正后方的 Row 4，全宽 Cols 1 <-> 3.7)
            bot.move("left", 2.05)
            bot.move("up", 0.50)
            bot.move("down", 0.50)
            bot.move("right", 2.05)
            bot.move("left", 2.05)
            bot.move("up", 0.50)
            # 南移至 Row 6.6 向东横扫
            bot.move("down", 0.72)
            bot.move("left", 0.26)
            bot.move("right", 2.05)
            bot.move("down", 0.50)
            # 南移至 Row 5.3 向西横扫
            bot.move("down", 0.70)
            bot.move("left", 0.25)
            bot.move("left", 2.05)
            bot.move("up", 0.50)
            # 南移压上 Row 4（仙品花坛正后方紧邻行，保持在 Rows 2..3 安全线之外）向东扫回 Col 1
            bot.move("down", 0.72)
            bot.move("left", 0.25)
            bot.move("right", 2.05)
            bot.move("down", 0.50)
        else:
            # 未开启仙品保护时：直接按斜率纵扫东半区全部 3 列 (Col 1 -> Col 2 -> Col 3)
            bot.move("left", 1.25)
            bot.move("up", 0.18)
            self._drive_rows_north(bot, steps=4, up_per_step=1.00, right_per_step=0.38)
            bot.move("left", 0.80)
            bot.move("up", 0.22)
            self._drive_rows_south(bot, steps=4, down_per_step=1.00, left_per_step=0.38)
            bot.move("left", 0.80)
            bot.move("up", 0.22)
            self._drive_rows_north(bot, steps=4, up_per_step=1.00, right_per_step=0.38)
        actions += 1

        if bot.should_stop:
            return actions

        # ---- 分段 B：西半区全部 24 格 (Cols 4, 5, 6 × Rows 1..8) 独立 R 复位零漂移纵扫 ----
        if not self._mount_cart(bot, cancel_hold_first=False):
            return actions
        self._prepare_cart_seed(bot, do_plant=do_plant, seed_tpl=seed_tpl)

        # 沿前排斜率分步抵达西半区内侧起点 (Row 1, Col 3.7 紧贴中缝)，采用 4 道加密纵扫确保中缝与最西边缘 0 遗漏
        bot.move("left", 1.25)
        bot.move("up", 0.20)
        for _ in range(3):
            bot.move("left", 0.70)
            bot.move("up", 0.20)

        # 道 1 (中缝内侧 Col 3.8): Row 1 -> Row 8
        self._drive_rows_north(bot, steps=4, up_per_step=1.05, right_per_step=0.39)
        # 横移 0.62s 至 道 2 (Col 4.6)
        bot.move("left", 0.62)
        bot.move("up", 0.17)
        # 道 2: Row 8 -> Row 1
        self._drive_rows_south(bot, steps=4, down_per_step=1.05, left_per_step=0.39)
        # 横移 0.62s 至 道 3 (Col 5.4)
        bot.move("left", 0.62)
        bot.move("up", 0.17)
        # 道 3: Row 1 -> Row 8
        self._drive_rows_north(bot, steps=4, up_per_step=1.05, right_per_step=0.39)
        # 横移 0.64s 至 道 4 (最西外沿列 Col 6.1)
        bot.move("left", 0.64)
        bot.move("up", 0.18)
        # 道 4: Row 8 -> Row 1
        self._drive_rows_south(bot, steps=4, down_per_step=1.05, left_per_step=0.39)
        actions += 1
        return actions

    # ==================== 牧场 15 格斜率标定轨迹 ====================
    def _run_ranch_sweep(self, bot: "FarmBot", passes: int = 2) -> int:
        """独立 R 复位上车，沿牧场 22° 右偏斜率完整纵扫左/中/右全部 3 列共 15 个动物栖架。"""
        if not self._mount_cart(bot, cancel_hold_first=True):
            logger.warning("未能挂载农耕小推车，中止牧场推车巡航。")
            return 0

        actions = 1
        # 从车位 (W=1.45, X=0) 进入牧场左前格 (Row 1, Col 1 墨花猪位)
        bot.move("right", 1.55)
        bot.move("up", 0.15)

        # 第 1 遍：Col 1 (前->后) -> Col 2 (后->前) -> Col 3 (前->后)
        # Col 1 左列（含左后角猫头鹰）
        self._drive_rows_north(bot, steps=3, up_per_step=1.18, right_per_step=0.40)
        # 切入 Col 2 中列后排
        bot.move("right", 0.92)
        bot.move("down", 0.24)
        # Col 2 中列 (后->前)
        self._drive_rows_south(bot, steps=3, down_per_step=1.18, left_per_step=0.40)
        # 切入 Col 3 右列前排
        bot.move("right", 0.92)
        bot.move("down", 0.24)
        # Col 3 右列 (前->后，含右后角猫头鹰)
        self._drive_rows_north(bot, steps=3, up_per_step=1.18, right_per_step=0.40)
        actions += 1

        if passes >= 2 and not bot.should_stop:
            # 等待 1.35s 让第 1 遍刚收获的动物完成『丰收』动画并切换为『饥饿』状态，随后反向扫回实现 100% 自动补满饲料并拾取藏品
            if not bot.dry_run:
                time.sleep(1.35)
            logger.info("[小推车·牧场] 执行第 2 遍反向补饲料与掉落物拾取复扫...")
            self._drive_rows_south(bot, steps=3, down_per_step=1.18, left_per_step=0.40)
            bot.move("left", 0.92)
            bot.move("up", 0.24)
            self._drive_rows_north(bot, steps=3, up_per_step=1.18, right_per_step=0.40)
            bot.move("left", 0.92)
            bot.move("up", 0.24)
            self._drive_rows_south(bot, steps=3, down_per_step=1.18, left_per_step=0.40)
            actions += 1

        return actions

    @staticmethod
    def _drive_rows_north(
        bot: "FarmBot", steps: int, up_per_step: float, right_per_step: float
    ) -> None:
        """按等轴菱形右倾斜率由前排向后排直线推进（保持在同一列正中央）。"""
        for _ in range(steps):
            if bot.should_stop:
                break
            bot.move("up", up_per_step, wait_after=False)
            bot.move("right", right_per_step, wait_after=True)

    @staticmethod
    def _drive_rows_south(
        bot: "FarmBot", steps: int, down_per_step: float, left_per_step: float
    ) -> None:
        """按等轴菱形斜率由后排向前排直线退回（保持在同一列正中央）。"""
        for _ in range(steps):
            if bot.should_stop:
                break
            bot.move("down", down_per_step, wait_after=False)
            bot.move("left", left_per_step, wait_after=True)

    # ==================== 车上种子装备与上下车控制 ====================
    def _prepare_cart_seed(self, bot: "FarmBot", do_plant: bool, seed_tpl: str) -> int:
        """在已骑乘小推车状态下，根据 do_plant 决定装备目标作物种子或清空手持。"""
        if bot.dry_run:
            return 0
        if not do_plant:
            bot.cancel_held_item()
            return 0

        scr = bot.screenshot()
        h, w = scr.shape[:2]
        cancel_roi: ROI = (int(w * 0.85), int(h * 0.65), w, int(h * 0.88))
        if bot.vision.find_one(scr, "cancel_hold", threshold=0.72, roi=cancel_roi) is not None:
            return 0

        logger.info("[小推车] 在车上打开养殖列表装备作物种子: %s", seed_tpl)
        bot.tap_point(int(w * 0.90), int(h * 0.87), label="车上打开养殖列表")
        time.sleep(0.85)

        screen = bot.screenshot()
        if seed_tpl and bot.vision.find_one(screen, seed_tpl, threshold=0.78) is None:
            crops_tab = bot.vision.find_one(screen, "tab_crops", threshold=0.72)
            if crops_tab is not None:
                bot.tap_match(crops_tab, wait_after=False)
                time.sleep(0.55)
                screen = bot.screenshot()

        confirm_roi: ROI = (int(w * 0.65), int(h * 0.72), w, int(h * 0.90))
        seed_match: Optional[MatchResult] = (
            bot.vision.find_one(screen, seed_tpl, threshold=0.78) if seed_tpl else None
        )
        if seed_match is not None:
            # 打开列表时若目标种子已处于默认高亮选中态，直接点黄色【选择】即可；否则先点种子再点【选择】
            confirm = bot.vision.find_one(screen, "plant_confirm", threshold=0.75, roi=confirm_roi)
            if not (confirm is not None and _is_yellow_button(screen, confirm)):
                bot.tap_match(seed_match, wait_after=False)
                time.sleep(0.55)
                screen = bot.screenshot()
                confirm = bot.vision.find_one(screen, "plant_confirm", threshold=0.75, roi=confirm_roi)
            if confirm is not None and _is_yellow_button(screen, confirm):
                logger.info("[小推车] 已选中目标种子 %s，确认手持播种！", seed_tpl)
                bot.tap_match(confirm, wait_after=False)
                time.sleep(0.50)
                return 2

        # 备选：若指定种子耗尽，仅在前两排常规作物槽位中自动选首个亮黄可用种子（避开第 4 排仙品槽位）
        logger.info("尝试在养殖列表常规作物区自动选择首个可用种子...")
        for ry in (0.35, 0.50):
            for rx in (0.70, 0.78, 0.85, 0.91):
                bot.tap_point(int(w * rx), int(h * ry), label="备选常规作物种子")
                time.sleep(0.40)
                cur = bot.screenshot()
                confirm = bot.vision.find_one(cur, "plant_confirm", threshold=0.75, roi=confirm_roi)
                if confirm is not None and _is_yellow_button(cur, confirm):
                    bot.tap_match(confirm, wait_after=False)
                    time.sleep(0.50)
                    return 2

        bot.close_modals()
        return 0

    def _is_mounted(self, bot: "FarmBot", screen: np.ndarray) -> bool:
        h, w = screen.shape[:2]
        space_roi: ROI = (int(w * 0.73), int(h * 0.80), int(w * 0.87), int(h * 0.97))
        return (
            bot.vision.find_one(
                screen, "btn_cart_dismount_space", threshold=0.45, roi=space_roi, edge=True
            )
            is not None
        )

    def _mount_cart(self, bot: "FarmBot", cancel_hold_first: bool = False) -> bool:
        """复位至中心木桥原点并走上前一步按 Q 骑上农耕小推车（内置随行伙伴与守护宠物抢占 Q 键防误触）。"""
        logger.info("复位至中心桥原点并挂载【农耕小推车】...")
        bot.reset_to_origin(cancel_hold=cancel_hold_first)
        bot.move("up", 1.45)
        time.sleep(0.32)

        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划按 Q 骑乘农耕小推车。")
            return True

        # 1. 若随行伙伴抢占了 Q 对话钮，先领完伙伴礼物再重新复位上车
        for _ in range(3):
            scr = bot.screenshot()
            h, w = scr.shape[:2]
            q_roi: ROI = (int(w * 0.76), int(h * 0.68), int(w * 0.88), int(h * 0.85))
            best_q = bot.vision.classify_best(
                scr,
                ["btn_talk_q", "btn_mount_cart_q", "btn_upgrade_q", "btn_cart_power_q", "btn_interact_q"],
                threshold=0.52,
                roi=q_roi,
                edge=True,
            )
            if best_q is not None and best_q.template_name == "btn_talk_q":
                logger.info("小推车旁随行伙伴抢占 Q 键，先完成伙伴对话领礼...")
                bot._trigger_q(scr)
                time.sleep(0.65)
                bot.advance_npc_dialogue()
                bot.reset_to_origin(cancel_hold=False)
                bot.move("up", 1.45)
                time.sleep(0.32)
                continue
            break

        # 2. 微调走位确保 Q 键显示为小推车骑乘图标 (btn_mount_cart_q)，避开跟脚守护宠物的装扮帽子 Q 键
        micro_steps = (
            (None, 0.0),
            ("up", 0.22),
            ("left", 0.22),
            ("right", 0.28),
            ("down", 0.28),
        )
        for offset_dir, offset_sec in micro_steps:
            bot.close_modals(max_attempts=2)
            if offset_dir is not None:
                bot.move(offset_dir, offset_sec)
                time.sleep(0.28)
            scr = bot.screenshot()
            if self._is_mounted(bot, scr):
                return True

            h, w = scr.shape[:2]
            q_roi = (int(w * 0.76), int(h * 0.68), int(w * 0.88), int(h * 0.85))
            mount_q = bot.vision.find_one(
                scr, "btn_mount_cart_q", threshold=0.58, roi=q_roi, edge=True
            )
            if mount_q is None and offset_dir is None:
                # 守护宠物刚跟到脚边遮挡了小推车 Q 键，先走下一步微调拉开与宠物距离
                logger.info("检测到守护宠物暂时抢占 Q 键，微调半步对齐小推车...")
                continue

            bot._trigger_q(scr)
            time.sleep(0.85)
            after = bot.screenshot()
            if self._is_mounted(bot, after):
                logger.info("已成功骑上【农耕小推车】！")
                return True
            if not bot.is_main_hud_visible(after):
                bot.close_modals(max_attempts=2)

        return False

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
            bot.tap_point(int(w * 0.80), int(h * 0.90), label="跳车")
            time.sleep(0.50)
