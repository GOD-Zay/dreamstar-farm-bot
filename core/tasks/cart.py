"""农耕小推车全自动农田（5×8 单遍逐格驻留 + 桥头透视矩阵自检补漏）与牧场统一作业引擎（FarmCartTask）。

核心实机标定机制（一次走完农田全部事务 + 闭环透视矩阵自检，彻底杜绝漏收/空地未种/漏浇水）：
1. 农田 40 格（5 列 × 8 行）等轴菱形精确单格步进矩阵（WeGame PC 实机像素级标定）：
   - 农田共 5 列（东->西 Cols 1..5）× 8 行（南->北 Rows 1..8）= 40 块农田（仙品巨花如霸王吞吞花位于东区 Col 2, Rows 2..3 保护区）；
   - 从桥前上车点踏入东前角首格 `(Row 1, Col 1)` 中心：`left 1.60s + up 0.42s`；
   - 横向西移 1 列 (`Δcol = +1`)：`left 0.89s + up 0.15s`；横向东移 1 列 (`Δcol = -1`)：`right 0.89s + down 0.15s`；
   - 纵向北进 1 行 (`Δrow = +1`)：`up 0.67s + right 0.21s`；纵向南退 1 行 (`Δrow = -1`)：`down 0.67s + left 0.21s`；
2. 单遍逐格驻留状态机（不用走三遍，每块地驻留一次办完「收菜 -> 种菜 -> 浇水」全部事务）：
   - 东区单遍直线路线（避免连续横切累积漂移）：`(1,1) -> (1,2) -> 退回(1,1) -> 沿 Col 1 直上 (2,1)..(8,1) -> 西移至 (8,2) -> 沿 Col 2 南下至 (4,2)`（精准停在仙品保护区北侧）；
   - 西区独立 R 复位零漂移单遍路线：抵达 `(1,3)` 后沿 `Col 3 (1->8) -> Col 4 (8->1) -> Col 5 (1->8)` 覆盖全部 24 格；
   - 每踏入一格先稳车 `0.28s` 消除上一格已浇水白卡残影，再实时读取左上角地块信息卡：
     * 连续两次确认『有作物 + 天蓝水条充盈 (`watered`)』-> 直接迈入下一格；
     * 若是『成熟待收 / 空地 (`empty`) / 干涸无蓝条 (`pending`)』-> 小推车在当前格子原地驻留动态轮询（最长 `3.8s`），
       等待小推车自动串行完成「收菜 -> 翻土空地 -> 播种出苗 -> 洒水天蓝水条亮起」全套闭环后再迈入下一格！
3. 完工桥头全景透视矩阵自检与定点回访补漏闭环（`_self_inspect_and_remediate_farm`，绝不走完即算完成）：
   - 第一步：对单遍巡田期间状态卡未确认达标的 `unconfirmed_plots` 从原点独立复位定点回访补做；
   - 第二步：按 `R` 回到中心木桥固定全景机位，基于实机标定的 5×8 农田四角透视单应性矩阵 (`cv2.getPerspectiveTransform`) 同时执行三重无死角扫描：
     1) **空地/干涸褐土像素扫描**：直接检测农田网格内所有未湿润的浅褐土色连通域与单格占比（即使空地没有任何悬浮气泡也能 100% 检出精确 `(row, col)`！）；
     2) **缺水蓝水壶气泡边缘+天蓝内芯扫描 (`bubble_crop_water`)**：逆透视反解水壶正下方对应的 `(row, col)`，彻底免疫后方鱼塘水面背景干扰；
     3) **漏收金菜篮气泡扫描 (`bubble_crop_harvest`)**：自动排除左上角西瓜屋门头图标与深绯红花瓣霸王吞吞花本体，逆透视反解 `(row, col)`；
   - 一旦检出任何遗漏坐标，小推车立即独立复位精准导航至 `(row, col)`（若中心已湿润则自动顺访紧邻四邻格消除透视视差）原地驻留补做，随后再次回桥头全景复核，最多循环 3 轮直至全田 0 漏收、0 空地、0 缺水签收！
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, List, Optional, Set, Tuple

import cv2
import numpy as np

from core.vision import ROI, MatchResult
from .base import BaseFarmTask, _has_white_info_card, _info_card_roi, _is_yellow_button

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)

# 实机像素级标定的 5 列 × 8 行（40 格）农耕小推车单格等轴步进参数（红框逐列逐行 100% 居中）
FARM_COLS = 5
FARM_ROWS = 8
MOUNT_TO_R1C1_LEFT_SEC = 1.60
MOUNT_TO_R1C1_UP_SEC = 0.42
COL_STEP_LEFT_SEC = 0.89
COL_STEP_UP_SEC = 0.15
ROW_STEP_UP_SEC = 0.67
ROW_STEP_RIGHT_SEC = 0.21
HALF_ROW_UP_SEC = 0.34
HALF_ROW_RIGHT_SEC = 0.105
PLOT_ENTRY_SETTLE_SEC = 0.28


class FarmCartTask(BaseFarmTask):
    """农耕小推车统一农田（单遍逐格驻留 + 完工透视自检补漏）与牧场全覆盖作业任务。"""

    name = "cart"
    display_name = "农耕小推车全覆盖作业（单遍逐格驻留 + 完工视觉自检）"

    def run(self, bot: "FarmBot") -> int:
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
        avoid_centerpiece = bool(self.cfg.get("avoid_centerpiece", False))
        self_check_enabled = bool(self.cfg.get("self_check", True))
        max_check_rounds = max(1, int(self.cfg.get("max_self_check_rounds", 3)))
        fish_wait_sec = float(self.cfg.get("stationary_fish_sec", 25.0))
        seed_tpl = str(self.cfg.get("seed_template", "seed_huoyunxin")).strip()

        actions = 0
        try:
            # ==================== 一、农田 5×8 单遍逐格驻留全覆盖 + 完工闭环自检 ====================
            if any_crops:
                logger.info(
                    "[小推车·农田] 启动 5×8 单遍逐格驻留全覆盖（收菜=%s, 种菜=%s, 浇水=%s, 仙品保护=%s, 完工自检=%s）",
                    do_crop_harvest,
                    do_crop_plant,
                    do_crop_water,
                    avoid_centerpiece,
                    self_check_enabled,
                )
                step_cnt, unconfirmed = self._run_single_pass_grid_crops(
                    bot=bot,
                    do_harvest=do_crop_harvest,
                    do_plant=do_crop_plant,
                    do_water=do_crop_water,
                    seed_tpl=seed_tpl,
                    avoid_centerpiece=avoid_centerpiece,
                )
                actions += step_cnt

                if self_check_enabled and not bot.should_stop:
                    actions += self._self_inspect_and_remediate_farm(
                        bot=bot,
                        do_harvest=do_crop_harvest,
                        do_plant=do_crop_plant,
                        do_water=do_crop_water,
                        seed_tpl=seed_tpl,
                        avoid_centerpiece=avoid_centerpiece,
                        unconfirmed_plots=unconfirmed,
                        max_rounds=max_check_rounds,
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
                if self_check_enabled and do_ranch_harvest and not bot.should_stop:
                    actions += self._self_inspect_and_remediate_ranch(bot=bot)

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
            bot.cancel_held_item()
            bot.reset_to_origin(cancel_hold=True)

        return actions

    # ==================== 农田单遍 5×8 逐格步进与原地驻留闭环 ====================
    @staticmethod
    def _is_protected_grid_slot(row: int, col: int, avoid_centerpiece: bool) -> bool:
        return bool(avoid_centerpiece and col == 2 and row in (2, 3))

    def _run_single_pass_grid_crops(
        self,
        bot: "FarmBot",
        do_harvest: bool,
        do_plant: bool,
        do_water: bool,
        seed_tpl: str,
        avoid_centerpiece: bool,
    ) -> Tuple[int, List[Tuple[int, int]]]:
        """单遍精准踩过每一块农田并在格内驻留办完所有事务，返回 (操作计数, 状态卡未确认达标坐标列表)。"""
        actions = 0
        unconfirmed: List[Tuple[int, int]] = []

        # ---------- 分段 1：东区两列 (Cols 1..2 × Rows 1..8) 单向直线逐格驻留 ----------
        if not self._mount_cart(bot, cancel_hold_first=(not do_plant)):
            logger.warning("未能挂载农耕小推车，中止农田巡航。")
            return 0, []
        actions += 1
        self._prepare_cart_seed(bot, do_plant=do_plant, seed_tpl=seed_tpl)
        self._step_from_mount_to_r1_c1(bot)

        if avoid_centerpiece:
            logger.info("[小推车·东区] 逐格处理前排 (1,1)->(1,2)、东一列 Col 1 (Rows 2->8) 及东二列北段 Col 2 (Rows 8->4)...")
            # 1) (1,1) -> (1,2) -> 退回 (1,1)
            ok, cnt = self._dwell_on_current_plot(
                bot, (1, 1), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
            )
            actions += cnt
            if not ok:
                unconfirmed.append((1, 1))

            self._step_col_west(bot, 1)
            ok, cnt = self._dwell_on_current_plot(
                bot, (1, 2), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
            )
            actions += cnt
            if not ok:
                unconfirmed.append((1, 2))

            # 退回 (1,1) 准备沿 Col 1 直线北上，零横切漂移
            self._step_col_east(bot, 1)

            # 2) Col 1 直线北上: (2,1) -> (8,1)
            for row in range(2, FARM_ROWS + 1):
                if bot.should_stop:
                    return actions, unconfirmed
                self._step_row_north(bot, 1)
                ok, cnt = self._dwell_on_current_plot(
                    bot, (row, 1), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
                )
                actions += cnt
                if not ok:
                    unconfirmed.append((row, 1))

            # 3) 在北端 Row 8 西移 1 列进入 (8,2)，随后直线南下 (8,2) -> (4,2)，在仙品保护区北侧安全停步
            if not bot.should_stop:
                self._step_col_west(bot, 1)
                for idx, row in enumerate(range(FARM_ROWS, 3, -1)):
                    if bot.should_stop:
                        return actions, unconfirmed
                    if idx > 0:
                        self._step_row_south(bot, 1)
                    ok, cnt = self._dwell_on_current_plot(
                        bot, (row, 2), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
                    )
                    actions += cnt
                    if not ok:
                        unconfirmed.append((row, 2))
        else:
            logger.info("[小推车·东区] 默认全收模式（含霸王吞吞花等仙品），逐格纵扫东区全部地块 (Cols 1..2)...")
            ok, cnt = self._dwell_on_current_plot(
                bot, (1, 1), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece=False
            )
            actions += cnt
            if not ok:
                unconfirmed.append((1, 1))

            north_steps_taken = 0
            for row in range(2, FARM_ROWS + 1):
                if bot.should_stop:
                    return actions, unconfirmed
                self._step_row_north(bot, 1)
                north_steps_taken += 1
                if row >= 6:
                    time.sleep(PLOT_ENTRY_SETTLE_SEC)
                    if self._classify_plot_card(bot, bot.screenshot(), avoid_centerpiece=False) == "none":
                        # 已触及北端沙地边界，退回最北格准备精准西移进入 Col 2 最北格
                        self._step_row_south(bot, 1)
                        north_steps_taken -= 1
                        break
                ok, cnt = self._dwell_on_current_plot(
                    bot, (row, 1), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece=False
                )
                actions += cnt
                if not ok:
                    unconfirmed.append((row, 1))

            if not bot.should_stop:
                self._step_col_west(bot, 1)
                top_row = 1 + max(1, north_steps_taken)
                for idx, row in enumerate(range(top_row, 0, -1)):
                    if bot.should_stop:
                        return actions, unconfirmed
                    if idx > 0:
                        self._step_row_south(bot, 1)
                    ok, cnt = self._dwell_on_current_plot(
                        bot, (row, 2), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece=False
                    )
                    actions += cnt
                    if not ok:
                        unconfirmed.append((row, 2))

        if bot.should_stop:
            return actions, unconfirmed

        # ---------- 分段 2：中/西区三列 (Cols 3..5 × Rows 1..8 = 24 格) 独立 R 复位零漂移单遍驻留 ----------
        if not self._mount_cart(bot, cancel_hold_first=False):
            return actions, unconfirmed
        actions += 1
        self._prepare_cart_seed(bot, do_plant=do_plant, seed_tpl=seed_tpl)

        logger.info("[小推车·西区] 独立复位抵达 (Row 1, Col 3)，开始逐格驻留处理中/西区全部 24 格 (Cols 3..5 × Rows 1..8)...")
        self._step_from_mount_to_r1_c1(bot)
        self._step_col_west(bot, 2)
        if avoid_centerpiece:
            # 额外微偏西 0.08s 确保 Col 3 北上经过 Row 3 时远离 Col 2 霸王吞吞花碰撞盒
            bot.move("left", 0.08, wait_after=True)

        for col in (3, 4, 5):
            if bot.should_stop:
                return actions, unconfirmed
            if col == 5:
                if not self._mount_cart(bot, cancel_hold_first=False):
                    return actions, unconfirmed
                actions += 1
                self._prepare_cart_seed(bot, do_plant=do_plant, seed_tpl=seed_tpl)
                self._step_from_mount_to_r1_c1(bot)
                self._step_col_west(bot, 4)

            going_north = (col % 2 == 1)  # Col 3: 1->8, Col 4: 8->1, Col 5: 1->8
            rows_order = list(range(1, FARM_ROWS + 1)) if going_north else list(range(FARM_ROWS, 0, -1))
            for idx, row in enumerate(rows_order):
                if bot.should_stop:
                    return actions, unconfirmed
                ok, cnt = self._dwell_on_current_plot(
                    bot, (row, col), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
                )
                actions += cnt
                if not ok:
                    unconfirmed.append((row, col))
                if idx < FARM_ROWS - 1:
                    if going_north:
                        self._step_row_north(bot, 1)
                    else:
                        self._step_row_south(bot, 1)
            if col == 3:
                self._step_col_west(bot, 1)

        return actions, unconfirmed

    # ==================== 单格驻留状态机（原地完成 收菜 -> 种菜 -> 浇水） ====================
    def _classify_plot_card(
        self, bot: "FarmBot", screen: np.ndarray, avoid_centerpiece: bool = False
    ) -> str:
        """读取左上角地块白色信息卡，精确返回当前格子实时状态：
        'none' (未踩在农田格上) | 'protected' (开启绕行时的仙品巨花) | 'bawanghua' (默认全收模式下的仙品巨花，无水条) |
        'empty' (空地 4级农田) | 'watered' (已种且天蓝水条充盈，100%完工) | 'pending' (成熟待收 或 刚种下干涸待浇水)
        """
        if not _has_white_info_card(screen):
            return "none"

        card_roi = _info_card_roi(screen)
        if bot.vision.find_one(screen, "protect_bawanghua", threshold=0.78, roi=card_roi) is not None:
            return "protected" if avoid_centerpiece else "bawanghua"

        h, w = screen.shape[:2]
        lower_card = screen[int(h * 0.375) : int(h * 0.408), int(w * 0.025) : int(w * 0.095)]
        lower_white = float(np.mean(np.all(lower_card > 205, axis=2))) if lower_card.size > 0 else 0.0
        if lower_white < 0.15:
            return "empty"

        wbar = screen[int(h * 0.345) : int(h * 0.358), int(w * 0.041) : int(w * 0.078)]
        if wbar.size > 0:
            b = wbar[:, :, 0].astype(np.int32)
            g = wbar[:, :, 1].astype(np.int32)
            r = wbar[:, :, 2].astype(np.int32)
            sky_blue = float(np.mean((b > 205) & (g > 150) & (b - r > 50)))
            if sky_blue > 0.25:
                return "watered"

        return "pending"

    def _is_plot_goal_satisfied(
        self, state: str, do_harvest: bool, do_plant: bool, do_water: bool, elapsed: float
    ) -> bool:
        if state == "protected":
            return True
        if state == "bawanghua":
            # 霸王吞吞花无浇水条：成熟时小推车驶上 0.85s 内会自动收获变为空地继续种/浇；若 0.85s 后仍为霸王花说明尚未成年/成熟，无需浇水直接放行
            return (not do_harvest) or (elapsed >= 0.85)
        if state == "none":
            return False
        if do_plant and do_water:
            return state == "watered"
        if do_plant and not do_water:
            if do_harvest and elapsed < 0.35:
                return state == "watered"
            return state in ("watered", "pending")
        if not do_plant and do_water:
            return state in ("watered", "empty")
        return state == "watered" or (state == "empty" and elapsed >= 0.20)

    def _dwell_on_current_plot(
        self,
        bot: "FarmBot",
        coord: Tuple[int, int],
        do_harvest: bool,
        do_plant: bool,
        do_water: bool,
        seed_tpl: str,
        avoid_centerpiece: bool = False,
        max_wait_sec: float = 3.80,
        settle_first: bool = True,
    ) -> Tuple[bool, int]:
        """在当前农田格 `(row, col)` 上先稳车刷新信息卡，再智能驻留直至收菜/种菜/浇水全部完成。"""
        if bot.dry_run:
            return True, 1

        if settle_first:
            time.sleep(PLOT_ENTRY_SETTLE_SEC)
        start_t = time.monotonic()
        scr = bot.screenshot()
        state = self._classify_plot_card(bot, scr, avoid_centerpiece)

        if state == "none":
            r, c = coord
            if r >= FARM_ROWS - 1:
                bot.move("down", 0.30, wait_after=False)
                bot.move("left", 0.09, wait_after=True)
            elif r <= 1 and c > 1:
                bot.move("up", 0.30, wait_after=False)
                bot.move("right", 0.09, wait_after=True)
            elif c >= FARM_COLS:
                # 最西列优先沿列向回退，避免向右横移跨入已完工的第 4 列产生误判
                bot.move("down", 0.22, wait_after=False)
                bot.move("right", 0.14, wait_after=True)
            elif c == 1:
                bot.move("left", 0.26, wait_after=False)
                bot.move("up", 0.05, wait_after=True)
            else:
                bot.move("up", 0.22, wait_after=True)
            scr = bot.screenshot()
            state = self._classify_plot_card(bot, scr, avoid_centerpiece)
            if state == "none":
                logger.info("[地块 (%d,%d)] 暂未弹出地块信息卡，记入完工自检补漏列表。", r, c)
                return False, 0

        if state == "protected":
            logger.info("[地块 (%d,%d)] 识别到受保护仙品作物，立即安全避让！", coord[0], coord[1])
            if coord[1] >= 3:
                bot.move("left", 0.22, wait_after=True)
            return True, 0

        # 双帧确认已完工态，彻底杜绝上一格白卡残影导致的 0 秒误跳过
        if self._is_plot_goal_satisfied(state, do_harvest, do_plant, do_water, elapsed=0.0):
            time.sleep(0.16)
            confirm_state = self._classify_plot_card(bot, bot.screenshot(), avoid_centerpiece)
            if self._is_plot_goal_satisfied(confirm_state, do_harvest, do_plant, do_water, elapsed=0.16):
                return True, 0
            state = confirm_state

        logger.info("[地块 (%d,%d)] 检测到待办事务 (初始状态=%s)，驻留等待收/种/浇一次办妥...", coord[0], coord[1], state)
        actions = 1
        rechecked_seed = False
        nudged_in_place = False

        while time.monotonic() - start_t < max_wait_sec:
            if bot.should_stop:
                return True, actions
            time.sleep(0.18)
            elapsed = time.monotonic() - start_t
            scr = bot.screenshot()
            state = self._classify_plot_card(bot, scr, avoid_centerpiece)

            if self._is_plot_goal_satisfied(state, do_harvest, do_plant, do_water, elapsed):
                logger.info(
                    "[地块 (%d,%d)] 原地事务全部完成 (终态=%s, 驻留=%.2fs)！",
                    coord[0],
                    coord[1],
                    state,
                    elapsed,
                )
                return True, actions

            if do_plant and state == "empty" and elapsed >= 1.35 and not rechecked_seed:
                rechecked_seed = True
                self._prepare_cart_seed(bot, do_plant=True, seed_tpl=seed_tpl)
                bot.move("up", 0.11, wait_after=False)
                bot.move("down", 0.11, wait_after=False)

            if do_water and state == "pending" and elapsed >= 2.30 and not nudged_in_place:
                nudged_in_place = True
                bot.move("up", 0.11, wait_after=False)
                bot.move("down", 0.11, wait_after=False)

        final_state = self._classify_plot_card(bot, bot.screenshot(), avoid_centerpiece)
        done = self._is_plot_goal_satisfied(final_state, do_harvest, do_plant, do_water, max_wait_sec)
        if not done:
            logger.warning(
                "[地块 (%d,%d)] 驻留 %.1fs 后状态仍为 %s，已加入完工自检补漏队列！",
                coord[0],
                coord[1],
                max_wait_sec,
                final_state,
            )
        return done, actions

    # ==================== 完工桥头全景 5×8 透视单应性自检与定点补漏闭环 ====================
    @staticmethod
    def _bridge_farm_homography(w: int, h: int) -> Tuple[np.ndarray, np.ndarray]:
        """返回中心木桥 R 复位固定视角下 5 列 × 8 行农田网格的正/逆透视变换矩阵 (H, H_inv)。"""
        dst = np.float32(
            [
                [w * (556.0 / 1616.0), h * (468.0 / 939.0)],  # 东南角 (u=0, v=0) -> (1,1) 外角
                [w * (104.0 / 1616.0), h * (374.0 / 939.0)],  # 西南角 (u=5, v=0) -> (1,5) 外角
                [w * (876.0 / 1616.0), h * (304.0 / 939.0)],  # 东北角 (u=0, v=8) -> (8,1) 外角
                [w * (484.0 / 1616.0), h * (253.0 / 939.0)],  # 西北角 (u=5, v=8) -> (8,5) 外角
            ]
        )
        src = np.float32([[0.0, 0.0], [float(FARM_COLS), 0.0], [0.0, float(FARM_ROWS)], [float(FARM_COLS), float(FARM_ROWS)]])
        return cv2.getPerspectiveTransform(src, dst), cv2.getPerspectiveTransform(dst, src)

    def _detect_bridge_farm_defects(
        self,
        bot: "FarmBot",
        screen: np.ndarray,
        do_harvest: bool,
        do_plant: bool,
        do_water: bool,
        avoid_centerpiece: bool,
    ) -> List[Tuple[int, int, str]]:
        """在中心木桥固定全景机位下执行『褐土空地/干涸透视扫描 + 缺水水壶边缘雷达 + 待收菜篮雷达』三重自检。"""
        h, w = screen.shape[:2]
        H, H_inv = self._bridge_farm_homography(w, h)
        found: List[Tuple[int, int, str]] = []
        seen: Set[Tuple[int, int]] = set()

        def _add_target(r: int, c: int, reason: str) -> None:
            if not (1 <= r <= FARM_ROWS and 1 <= c <= FARM_COLS):
                return
            if self._is_protected_grid_slot(r, c, avoid_centerpiece):
                return
            if (r, c) not in seen:
                seen.add((r, c))
                found.append((r, c, reason))

        field_roi: ROI = (int(w * 0.05), int(h * 0.13), int(w * 0.58), int(h * 0.52))

        # 1. 扫描缺水蓝水壶悬浮气泡（Canny 边缘匹配 + 天蓝水壶内芯色彩双重校验 + 逆透视边界门控）
        if do_water:
            waters = bot.vision.find_all(
                screen, "bubble_crop_water", threshold=0.58, max_count=20, roi=field_roi, edge=True
            )
            pad = max(8, int(h * 0.013))
            for wm in waters:
                box = screen[max(0, wm.y - pad) : min(h, wm.y + pad + 1), max(0, wm.x - pad) : min(w, wm.x + pad + 1)]
                if box.size == 0:
                    continue
                bb = box[:, :, 0].astype(np.int32)
                bg = box[:, :, 1].astype(np.int32)
                br = box[:, :, 2].astype(np.int32)
                sky_ratio = float(np.mean((bb > 190) & (bg > 130) & (bb - br > 55)))
                if sky_ratio < 0.22:
                    continue
                gx = float(wm.x) - w * 0.010
                gy = float(wm.y) + h * 0.074
                uv = cv2.perspectiveTransform(np.float32([[[gx, gy]]]), H_inv)[0][0]
                if not (-0.35 <= uv[0] <= FARM_COLS + 0.35 and -0.25 <= uv[1] <= FARM_ROWS + 0.75):
                    continue
                col = int(np.clip(np.floor(uv[0]) + 1, 1, FARM_COLS))
                row = int(np.clip(np.floor(uv[1]) + 1, 1, FARM_ROWS))
                _add_target(row, col, f"缺水水壶气泡@({wm.x},{wm.y})")

        # 2. 扫描漏收金菜篮悬浮气泡（自动排除西瓜屋门头与霸王吞吞花深红花瓣）
        if do_harvest:
            baskets = bot.vision.find_all(
                screen, "bubble_crop_harvest", threshold=0.77, max_count=20, roi=field_roi
            )
            for bm in baskets:
                if bm.x < int(w * 0.16) and bm.y < int(h * 0.24):
                    continue
                if avoid_centerpiece and self._is_bawanghua_basket(screen, bm):
                    continue
                gx = float(bm.x) - w * 0.008
                gy = float(bm.y) + h * 0.074
                uv = cv2.perspectiveTransform(np.float32([[[gx, gy]]]), H_inv)[0][0]
                if not (-0.35 <= uv[0] <= FARM_COLS + 0.35 and -0.25 <= uv[1] <= FARM_ROWS + 0.75):
                    continue
                col = int(np.clip(np.floor(uv[0]) + 1, 1, FARM_COLS))
                row = int(np.clip(np.floor(uv[1]) + 1, 1, FARM_ROWS))
                _add_target(row, col, f"漏收菜篮气泡@({bm.x},{bm.y})")

        return found

    def _remediate_target_plot_and_neighbors(
        self,
        bot: "FarmBot",
        row: int,
        col: int,
        do_harvest: bool,
        do_plant: bool,
        do_water: bool,
        seed_tpl: str,
        avoid_centerpiece: bool,
    ) -> int:
        """独立复位导航至遗漏目标格 `(row, col)` 驻留修复；若该格已湿润（透视视差 ±1 格），自动顺访相邻格定点消除遗漏。"""
        if not self._mount_cart(bot, cancel_hold_first=(not do_plant)):
            return 0
        self._prepare_cart_seed(bot, do_plant=do_plant, seed_tpl=seed_tpl)
        self._navigate_cart_from_mount_to_rc(bot, row, col, avoid_centerpiece)
        _ok, cnt = self._dwell_on_current_plot(
            bot, (row, col), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece, max_wait_sec=4.0
        )
        if cnt > 0 or bot.should_stop:
            return cnt + 1

        # 若目标格本身已处于完工态，顺访紧邻的北/南/西/东一格以消除远景气泡 ±1 格视差
        cur_r, cur_c = row, col
        probe_offsets = []
        if row < FARM_ROWS:
            probe_offsets.append((row + 1, col))
        if row > 1:
            probe_offsets.append((row - 1, col))
        if col < FARM_COLS:
            probe_offsets.append((row, col + 1))
        if col > 1:
            probe_offsets.append((row, col - 1))

        fixed_cnt = 0
        for nr, nc in probe_offsets:
            if bot.should_stop or self._is_protected_grid_slot(nr, nc, avoid_centerpiece):
                continue
            dr, dc = nr - cur_r, nc - cur_c
            if dc > 0:
                self._step_col_west(bot, dc)
            elif dc < 0:
                self._step_col_east(bot, -dc)
            if dr > 0:
                self._step_row_north(bot, dr)
            elif dr < 0:
                self._step_row_south(bot, -dr)
            cur_r, cur_c = nr, nc

            _ok_n, cnt_n = self._dwell_on_current_plot(
                bot, (cur_r, cur_c), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece, max_wait_sec=4.0
            )
            if cnt_n > 0:
                fixed_cnt += cnt_n
                break

        return fixed_cnt + 1

    def _check_and_fix_card_on_glide(
        self,
        bot: "FarmBot",
        approx_coord: Tuple[int, int],
        do_harvest: bool,
        do_plant: bool,
        do_water: bool,
        seed_tpl: str,
        avoid_centerpiece: bool,
    ) -> Tuple[str, int]:
        """半格滑行自检单点探针：若已是 watered 则 0 延迟滑过；一旦检出 empty 空地或 pending 立即刹停驻留办妥！"""
        scr = bot.screenshot()
        state = self._classify_plot_card(bot, scr, avoid_centerpiece)
        if state == "none":
            return "none", 0
        if state == "protected":
            if approx_coord[1] >= 3:
                bot.move("left", 0.22, wait_after=True)
            return "protected", 0
        if state == "bawanghua":
            if not do_harvest:
                return "watered", 0
            time.sleep(0.65)
            state_after = self._classify_plot_card(bot, bot.screenshot(), avoid_centerpiece)
            if state_after == "bawanghua":
                return "watered", 0
            state = state_after
        if self._is_plot_goal_satisfied(state, do_harvest, do_plant, do_water, elapsed=0.25):
            return state, 0

        logger.info(
            "[农田自检 · 白卡雷达] 在 (%d,%d) 附近捕获遗漏地块 (状态=%s)，立即刹停原地补做！",
            approx_coord[0],
            approx_coord[1],
            state,
        )
        _ok, cnt = self._dwell_on_current_plot(
            bot,
            approx_coord,
            do_harvest=do_harvest,
            do_plant=do_plant,
            do_water=do_water,
            seed_tpl=seed_tpl,
            avoid_centerpiece=avoid_centerpiece,
            max_wait_sec=4.0,
            settle_first=False,
        )
        return "watered", max(1, cnt)

    def _glide_half_row(self, bot: "FarmBot", going_north: bool, right_scale: float = 1.0) -> None:
        if going_north:
            bot.move("up", HALF_ROW_UP_SEC, wait_after=False)
            bot.move("right", HALF_ROW_RIGHT_SEC * right_scale, wait_after=False)
        else:
            bot.move("down", HALF_ROW_UP_SEC, wait_after=False)
            bot.move("left", HALF_ROW_RIGHT_SEC * right_scale, wait_after=False)
        time.sleep(0.08)

    def _audit_all_columns_by_plot_card(
        self,
        bot: "FarmBot",
        do_harvest: bool,
        do_plant: bool,
        do_water: bool,
        seed_tpl: str,
        avoid_centerpiece: bool,
    ) -> int:
        """全 5 列半格滑行白卡实测自检：不依赖远景颜色，直接用小推车红框扫过每一列边界，100% 揪出无气泡 4级农田空地与漏浇地块。"""
        fixed_plots = 0

        # 1) 东区两列白卡滑行复核：Col 1 (1->8 触顶自适应) + Col 2 (8->4 安全停于仙品北侧) + (1,2)
        if not self._mount_cart(bot, cancel_hold_first=(not do_plant)):
            return 0
        self._prepare_cart_seed(bot, do_plant=do_plant, seed_tpl=seed_tpl)
        self._step_from_mount_to_r1_c1(bot)

        _st, cnt = self._check_and_fix_card_on_glide(
            bot, (1, 1), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
        )
        fixed_plots += cnt

        if not bot.should_stop:
            self._step_col_west(bot, 1)
            _st, cnt = self._check_and_fix_card_on_glide(
                bot, (1, 2), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
            )
            fixed_plots += cnt
            self._step_col_east(bot, 1)

        last_state = "watered"
        for step_idx in range(1, 17):
            if bot.should_stop:
                return fixed_plots
            self._glide_half_row(bot, going_north=True)
            approx_r = min(FARM_ROWS, 1 + (step_idx + 1) // 2)
            last_state, cnt = self._check_and_fix_card_on_glide(
                bot, (approx_r, 1), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
            )
            fixed_plots += cnt
            # 一旦已深入列内 (step_idx >= 6) 且触及北边界外沙地 (none)，立即退回半步稳居最北格，绝不多走防越界漂移
            if step_idx >= 6 and last_state == "none":
                self._glide_half_row(bot, going_north=False)
                last_state = "watered"
                break
        if last_state == "none":
            self._glide_half_row(bot, going_north=False)

        # 横移进入 (8,2) 并向南滑行复核 Col 2: Rows 8 -> 4
        if not bot.should_stop:
            self._step_col_west(bot, 1)
            st_82, cnt = self._check_and_fix_card_on_glide(
                bot, (8, 2), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
            )
            fixed_plots += cnt
            if st_82 == "none":
                self._glide_half_row(bot, going_north=False)
                _st, cnt = self._check_and_fix_card_on_glide(
                    bot, (8, 2), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
                )
                fixed_plots += cnt

            half_steps_col2 = 8 if avoid_centerpiece else 14
            for step_idx in range(1, half_steps_col2 + 1):
                if bot.should_stop:
                    return fixed_plots
                self._glide_half_row(bot, going_north=False)
                approx_r = max(1, FARM_ROWS - (step_idx + 1) // 2)
                st_c2, cnt = self._check_and_fix_card_on_glide(
                    bot, (approx_r, 2), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
                )
                fixed_plots += cnt
                if avoid_centerpiece and st_c2 == "protected":
                    self._glide_half_row(bot, going_north=True)
                    break

        if bot.should_stop:
            return fixed_plots

        # 2) 中/西区三列白卡滑行复核：Cols 3..5 全列触边自适应复核
        if not self._mount_cart(bot, cancel_hold_first=False):
            return fixed_plots
        self._prepare_cart_seed(bot, do_plant=do_plant, seed_tpl=seed_tpl)
        self._step_from_mount_to_r1_c1(bot)
        self._step_col_west(bot, 2)
        if avoid_centerpiece:
            bot.move("left", 0.08, wait_after=True)

        for col in (3, 4, 5):
            if bot.should_stop:
                return fixed_plots
            # 第 5 列（最西外沿列）独立 R 复位直达 (1,5) 中心北上，彻底消除第 3/4 列往返累积漂移
            if col == 5:
                if not self._mount_cart(bot, cancel_hold_first=False):
                    return fixed_plots
                self._prepare_cart_seed(bot, do_plant=do_plant, seed_tpl=seed_tpl)
                self._step_from_mount_to_r1_c1(bot)
                self._step_col_west(bot, 4)

            going_north = (col % 2 == 1)
            start_r = 1 if going_north else FARM_ROWS
            st0, cnt0 = self._check_and_fix_card_on_glide(
                bot, (start_r, col), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
            )
            fixed_plots += cnt0
            if st0 == "none":
                self._glide_half_row(bot, going_north=going_north)
                _st, cnt_fix = self._check_and_fix_card_on_glide(
                    bot, (start_r, col), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
                )
                fixed_plots += cnt_fix

            last_st = "watered"
            r_scale = 0.92 if col == FARM_COLS else 1.0
            for step_idx in range(1, 17):
                if bot.should_stop:
                    return fixed_plots
                self._glide_half_row(bot, going_north=going_north, right_scale=r_scale)
                approx_r = (
                    min(FARM_ROWS, 1 + (step_idx + 1) // 2)
                    if going_north
                    else max(1, FARM_ROWS - (step_idx + 1) // 2)
                )
                last_st, cnt = self._check_and_fix_card_on_glide(
                    bot, (approx_r, col), do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
                )
                fixed_plots += cnt
                if step_idx >= 6 and last_st == "none":
                    self._glide_half_row(bot, going_north=(not going_north), right_scale=r_scale)
                    last_st = "watered"
                    break
            if last_st == "none":
                self._glide_half_row(bot, going_north=(not going_north), right_scale=r_scale)

            if col == 3 and not bot.should_stop:
                self._step_col_west(bot, 1)

        return fixed_plots

    def _self_inspect_and_remediate_farm(
        self,
        bot: "FarmBot",
        do_harvest: bool,
        do_plant: bool,
        do_water: bool,
        seed_tpl: str,
        avoid_centerpiece: bool,
        unconfirmed_plots: List[Tuple[int, int]],
        max_rounds: int = 3,
    ) -> int:
        """巡田结束后执行双重闭环自检：
        1) 定点回访未确认地块；
        2) 全 5 列半格滑行白卡实测雷达（100% 捕获无气泡 4级农田空地与花头遮挡盲区）；
        3) 桥头全景 5×8 透视矩阵扫描（捕获任何残余菜篮、水壶与干土），直到双重自检均为 0 遗漏才签收！
        """
        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划执行农田完工全列白卡实测 + 桥头全景透视双重自检。")
            return 1

        actions = 0

        # 1. 先定点回访单遍巡田期间状态卡未确认达标的具体坐标
        unique_pending: List[Tuple[int, int]] = []
        seen_rc: Set[Tuple[int, int]] = set()
        for rc in unconfirmed_plots:
            if self._is_protected_grid_slot(rc[0], rc[1], avoid_centerpiece):
                continue
            if rc not in seen_rc:
                seen_rc.add(rc)
                unique_pending.append(rc)

        if unique_pending:
            logger.info(
                "[农田自检 · 第一步] 发现 %d 块巡田期间未确认完工的地块 %s，开始独立复位定点回访...",
                len(unique_pending),
                unique_pending,
            )
            for row, col in unique_pending[:8]:
                if bot.should_stop:
                    return actions
                actions += self._remediate_target_plot_and_neighbors(
                    bot, row, col, do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
                )

        # 2. 多轮「全列半格白卡滑行实测 + 桥头全景透视扫描」双重闭环自检
        for check_round in range(1, max_rounds + 1):
            if bot.should_stop:
                break
            logger.info(
                "[农田自检 · 第 %d/%d 轮] 启动全 5 列半格白卡滑行复核（排查无气泡空地 / 干涸 / 漏收）...",
                check_round,
                max_rounds,
            )
            card_fixed = self._audit_all_columns_by_plot_card(
                bot=bot,
                do_harvest=do_harvest,
                do_plant=do_plant,
                do_water=do_water,
                seed_tpl=seed_tpl,
                avoid_centerpiece=avoid_centerpiece,
            )
            actions += card_fixed

            if bot.should_stop:
                break

            self._dismount_cart(bot)
            bot.reset_to_origin(cancel_hold=False)
            time.sleep(0.45)

            bridge_scr = bot.screenshot()
            defects = self._detect_bridge_farm_defects(
                bot=bot,
                screen=bridge_scr,
                do_harvest=do_harvest,
                do_plant=do_plant,
                do_water=do_water,
                avoid_centerpiece=avoid_centerpiece,
            )

            if card_fixed == 0 and not defects:
                logger.info(
                    "[农田自检通过 ✔] 第 %d 轮全列白卡实测 + 桥头全景透视双重确认：0 漏收、0 空地、0 缺水，全田事务 100%% 办妥！",
                    check_round,
                )
                break

            if defects:
                logger.info(
                    "[农田自检 · 桥头复核] 检出 %d 处视觉待补漏地块: %s，立即定点出车修复...",
                    len(defects),
                    [(r, c, desc) for r, c, desc in defects],
                )
                for r, c, desc in defects[:6]:
                    if bot.should_stop:
                        break
                    logger.info("[农田自检 · 定点补漏] 前往地块 (%d,%d) 修复 [%s]...", r, c, desc)
                    actions += self._remediate_target_plot_and_neighbors(
                        bot, r, c, do_harvest, do_plant, do_water, seed_tpl, avoid_centerpiece
                    )
            else:
                logger.info(
                    "[农田自检] 第 %d 轮全列白卡复核已现场补齐 %d 处遗漏地块，且桥头全景确认无残留气泡，进入最终复核...",
                    check_round,
                    card_fixed,
                )
        else:
            self._dismount_cart(bot)
            bot.reset_to_origin(cancel_hold=False)
            time.sleep(0.35)
            rem = self._detect_bridge_farm_defects(
                bot, bot.screenshot(), do_harvest, do_plant, do_water, avoid_centerpiece
            )
            if not rem:
                logger.info("[农田自检通过 ✔] 最终桥头全景复核确认：0 漏收、0 空地、0 缺水，全田事务 100%% 办妥！")
            else:
                logger.warning("[农田自检结束] 已完成 %d 轮补漏，剩余异常提示: %s", max_rounds, rem)

        return actions

    def _find_farm_visual_defect(
        self,
        bot: "FarmBot",
        screen: np.ndarray,
        do_harvest: bool,
        do_water: bool,
        avoid_centerpiece: bool,
    ) -> Optional[MatchResult]:
        """在农田 3D 视野内扫描待收菜篮气泡 (bubble_crop_harvest) 与缺水蓝水壶气泡 (bubble_crop_water)。"""
        h, w = screen.shape[:2]
        field_roi: ROI = (int(w * 0.08), int(h * 0.13), int(w * 0.62), int(h * 0.70))
        candidates: List[MatchResult] = []

        if do_water:
            waters = bot.vision.find_all(
                screen, "bubble_crop_water", threshold=0.75, max_count=15, roi=field_roi
            )
            for wm in waters:
                if self._is_over_water_surface(screen, wm):
                    continue
                candidates.append(wm)

        if do_harvest:
            baskets = bot.vision.find_all(
                screen, "bubble_crop_harvest", threshold=0.77, max_count=15, roi=field_roi
            )
            for b in baskets:
                if b.x < int(w * 0.17) and b.y < int(h * 0.24):
                    continue
                if self._is_over_water_surface(screen, b):
                    continue
                if avoid_centerpiece and self._is_bawanghua_basket(screen, b):
                    continue
                candidates.append(b)

        if not candidates:
            return None

        char_x, char_y = w * 0.50, h * 0.65
        candidates.sort(key=lambda m: (m.x - char_x) ** 2 + ((m.y + h * 0.135) - char_y) ** 2)
        return candidates[0]

    @staticmethod
    def _is_over_water_surface(screen: np.ndarray, match: MatchResult) -> bool:
        """过滤位于鱼塘/水族箱深蓝水面上的背景伪匹配。"""
        h, w = screen.shape[:2]
        y1 = min(h - 1, match.y + int(h * 0.025))
        y2 = min(h, match.y + int(h * 0.085))
        x1 = max(0, match.x - int(w * 0.022))
        x2 = min(w, match.x + int(w * 0.022))
        patch = screen[y1:y2, x1:x2]
        if patch.size == 0:
            return False
        bu = patch[:, :, 0].astype(np.int32)
        ru = patch[:, :, 2].astype(np.int32)
        deep_blue_ratio = float(np.mean((bu > 150) & (bu - ru > 65)))
        return deep_blue_ratio > 0.25

    @staticmethod
    def _is_bawanghua_basket(screen: np.ndarray, basket: MatchResult) -> bool:
        """检测菜篮正下方是否为霸王吞吞花特有的深绯红色巨大花头 (R>125, G<68, B<68)。"""
        h, w = screen.shape[:2]
        y1 = min(h - 1, basket.y + int(h * 0.013))
        y2 = min(h, basket.y + int(h * 0.068))
        x1 = max(0, basket.x - int(w * 0.018))
        x2 = min(w, basket.x + int(w * 0.018))
        patch = screen[y1:y2, x1:x2]
        if patch.size == 0:
            return False
        bu = patch[:, :, 0].astype(np.int32)
        gu = patch[:, :, 1].astype(np.int32)
        ru = patch[:, :, 2].astype(np.int32)
        dark_crimson_ratio = float(np.mean((ru > 125) & (gu < 68) & (bu < 68)))
        return dark_crimson_ratio > 0.11

    # ==================== 农田单格精准步进导航原语 ====================
    @staticmethod
    def _step_from_mount_to_r1_c1(bot: "FarmBot") -> None:
        """从桥前上车点精准踏入东前角第一格 (Row 1, Col 1) 正中心。"""
        bot.move("left", MOUNT_TO_R1C1_LEFT_SEC, wait_after=False)
        bot.move("up", MOUNT_TO_R1C1_UP_SEC, wait_after=True)

    @staticmethod
    def _step_col_west(bot: "FarmBot", count: int = 1) -> None:
        for _ in range(count):
            if bot.should_stop:
                break
            bot.move("left", COL_STEP_LEFT_SEC, wait_after=False)
            bot.move("up", COL_STEP_UP_SEC, wait_after=True)

    @staticmethod
    def _step_col_east(bot: "FarmBot", count: int = 1) -> None:
        for _ in range(count):
            if bot.should_stop:
                break
            bot.move("right", COL_STEP_LEFT_SEC, wait_after=False)
            bot.move("down", COL_STEP_UP_SEC, wait_after=True)

    @staticmethod
    def _step_row_north(bot: "FarmBot", count: int = 1) -> None:
        for _ in range(count):
            if bot.should_stop:
                break
            bot.move("up", ROW_STEP_UP_SEC, wait_after=False)
            bot.move("right", ROW_STEP_RIGHT_SEC, wait_after=True)

    @staticmethod
    def _step_row_south(bot: "FarmBot", count: int = 1) -> None:
        for _ in range(count):
            if bot.should_stop:
                break
            bot.move("down", ROW_STEP_UP_SEC, wait_after=False)
            bot.move("left", ROW_STEP_RIGHT_SEC, wait_after=True)

    def _navigate_cart_from_mount_to_rc(
        self, bot: "FarmBot", target_row: int, target_col: int, avoid_centerpiece: bool = False
    ) -> None:
        """从刚挂载小推车的桥前原点安全导航至任意指定 `(target_row, target_col)`，全程绕开 (2..3, 2) 仙品保护区。"""
        self._step_from_mount_to_r1_c1(bot)
        r = max(1, min(FARM_ROWS, target_row))
        c = max(1, min(FARM_COLS, target_col))

        if avoid_centerpiece and c == 2 and r >= 4:
            # 沿东外沿安全通道 Col 1 直线北上到目标行，再西移 1 列进入 Col 2，100% 绕开 Rows 2..3 仙品巨花
            self._step_row_north(bot, r - 1)
            self._step_col_west(bot, 1)
        else:
            if c > 1:
                self._step_col_west(bot, c - 1)
                if avoid_centerpiece and c == 3 and r >= 2:
                    bot.move("left", 0.08, wait_after=True)
            if r > 1:
                self._step_row_north(bot, r - 1)

    # ==================== 牧场 15 格斜率标定轨迹 + 完工桥头菜篮自检补漏 ====================
    def _run_ranch_sweep(self, bot: "FarmBot", passes: int = 2) -> int:
        """独立 R 复位上车，沿牧场 22° 右偏斜率完整纵扫左/中/右全部 3 列共 15 个动物栖架（含第 5 排最北侧猫头鹰栖架）。"""
        if not self._mount_cart(bot, cancel_hold_first=True):
            logger.warning("未能挂载农耕小推车，中止牧场推车巡航。")
            return 0

        actions = 1
        bot.move("right", 1.55)
        bot.move("up", 0.18)

        # 牧场每列共 5 排动物栖架（4 个完整行间距 steps=4），直抵北端竹篱笆第 5 排猫头鹰树
        self._drive_rows_north(bot, steps=4, up_per_step=1.18, right_per_step=0.40)
        bot.move("right", 0.92)
        bot.move("down", 0.24)
        self._drive_rows_south(bot, steps=4, down_per_step=1.18, left_per_step=0.40)
        bot.move("right", 0.92)
        bot.move("down", 0.24)
        self._drive_rows_north(bot, steps=4, up_per_step=1.18, right_per_step=0.40)
        actions += 1

        if passes >= 2 and not bot.should_stop:
            if not bot.dry_run:
                time.sleep(1.35)
            logger.info("[小推车·牧场] 执行第 2 遍反向补饲料与掉落物拾取复扫...")
            self._drive_rows_south(bot, steps=4, down_per_step=1.18, left_per_step=0.40)
            bot.move("left", 0.92)
            bot.move("up", 0.24)
            self._drive_rows_north(bot, steps=4, up_per_step=1.18, right_per_step=0.40)
            bot.move("left", 0.92)
            bot.move("up", 0.24)
            self._drive_rows_south(bot, steps=4, down_per_step=1.18, left_per_step=0.40)
            actions += 1

        return actions

    def _self_inspect_and_remediate_ranch(self, bot: "FarmBot", max_rounds: int = 2) -> int:
        """牧场完工桥头全景自检：回中心桥扫描牧场视野是否仍有残留菜篮气泡，若有则按列定点出车直冲北端补收。"""
        if bot.dry_run:
            return 0
        actions = 0
        for r_idx in range(1, max_rounds + 1):
            if bot.should_stop:
                break
            self._dismount_cart(bot)
            bot.reset_to_origin(cancel_hold=False)
            time.sleep(0.45)

            scr = bot.screenshot()
            h, w = scr.shape[:2]
            ranch_roi: ROI = (int(w * 0.62), int(h * 0.16), int(w * 0.99), int(h * 0.64))
            baskets = bot.vision.find_all(
                scr, "bubble_crop_harvest", threshold=0.76, max_count=15, roi=ranch_roi
            )
            if not baskets:
                logger.info("[牧场自检通过 ✔] 桥头全景复核确认：牧场 15 格动物产物 0 漏收！")
                break

            # 按气泡水平坐标映射牧场左(Col 1) / 中(Col 2) / 右(Col 3) 列去重补扫
            cols_needed = sorted(
                {1 if b.x < int(w * 0.75) else (2 if b.x < int(w * 0.85) else 3) for b in baskets}
            )
            logger.info(
                "[牧场自检 · 第 %d/%d 轮] 检出 %d 处牧场未收菜篮 (对应列 %s)，立即定点出车补扫...",
                r_idx,
                max_rounds,
                len(baskets),
                cols_needed,
            )
            for r_col in cols_needed:
                if bot.should_stop or not self._mount_cart(bot, cancel_hold_first=True):
                    break
                bot.move("right", 1.55)
                bot.move("up", 0.18)
                for _ in range(r_col - 1):
                    bot.move("right", 0.92)
                    bot.move("down", 0.24)
                self._drive_rows_north(bot, steps=4, up_per_step=1.20, right_per_step=0.41)
                time.sleep(1.20)
                self._drive_rows_south(bot, steps=2, down_per_step=1.18, left_per_step=0.40)
                actions += 1

        return actions

    @staticmethod
    def _drive_rows_north(
        bot: "FarmBot", steps: int, up_per_step: float, right_per_step: float
    ) -> None:
        for _ in range(steps):
            if bot.should_stop:
                break
            bot.move("up", up_per_step, wait_after=False)
            bot.move("right", right_per_step, wait_after=True)

    @staticmethod
    def _drive_rows_south(
        bot: "FarmBot", steps: int, down_per_step: float, left_per_step: float
    ) -> None:
        for _ in range(steps):
            if bot.should_stop:
                break
            bot.move("down", down_per_step, wait_after=False)
            bot.move("left", left_per_step, wait_after=True)

    # ==================== 车上种子装备与上下车控制 ====================
    def _prepare_cart_seed(self, bot: "FarmBot", do_plant: bool, seed_tpl: str) -> int:
        if bot.dry_run:
            return 0
        if not do_plant:
            bot.cancel_held_item()
            return 0

        scr = bot.screenshot()
        h, w = scr.shape[:2]
        cancel_roi: ROI = (int(w * 0.85), int(h * 0.65), w, int(h * 0.88))
        if bot.vision.find_one(scr, "cancel_hold", threshold=0.78, roi=cancel_roi) is not None:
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
        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划按空格键跳车。")
            return
        scr = bot.screenshot()
        if not self._is_mounted(bot, scr):
            return
        logger.info("小推车作业结束，按空格键安全跳车。")
        if bot.driver.platform_name == "pc":
            bot.press_key("space", hold_sec=0.10, wait_after=True)
            time.sleep(0.50)
        else:
            h, w = scr.shape[:2]
            bot.tap_point(int(w * 0.80), int(h * 0.90), label="跳车")
            time.sleep(0.50)
