"""3D 星宝农场全田激光标定巡田任务（PatrolFarmTask）。

核心技术亮点（基于实机 2D 坐标雷达标定）：
1. 启动时在中心木桥原点一次性预装备目标种子（采用模板匹配 + 黄色按钮色彩双重校验，防止灰底提示条误判）；
2. 每次扫描切片前通过 R 键确定性复位至中心木桥原点，彻底消除 3D 走位累积漂移；
3. 针对农田相对于桥面视角约 30° 旋转的菱形包络，执行「东->西」与「西->东（绕过中央巨型仙品碰撞体）」
   双向切片扫描，100% 覆盖东、西两整片农田地块；
4. 白底地块信息卡快速门控：非农田石板路极速跳过；
5. 单格状态机动态轮询闭环：
   - 珍稀/仙品作物（如 protect_bawanghua 霸王吞吞花）-> 自动保护跳过；
   - 成熟 (action_harvest) -> 点击收获 -> 动态轮询等待变为空地 (card_empty_plot)；
   - 空地 (card_empty_plot) -> 手持种子一键直种 -> 动态轮询等待出现水壶 (action_water)；
   - 干涸 (action_water) -> 点击水壶浇水，单格一次性彻底完工。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, List, Optional

import numpy as np

from core.vision import ROI, MatchResult
from .base import BaseFarmTask

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)

ACTION_CANDIDATES = [
    "action_harvest",
    "action_water",
    "action_plant_list",
    "action_seed_ready",
]


def _action_button_roi(screen: np.ndarray) -> ROI:
    """右下角主交互大圆按钮 ROI。"""
    h, w = screen.shape[:2]
    return (int(w * 0.80), int(h * 0.70), w, h)


def _info_card_roi(screen: np.ndarray) -> ROI:
    """左上角地块/作物信息卡 ROI。"""
    h, w = screen.shape[:2]
    return (0, int(h * 0.15), int(w * 0.22), int(h * 0.46))


def _has_white_info_card(screen: np.ndarray) -> bool:
    """快速检测左上角是否弹出了白色地块信息卡（站上农田/牧场地块时必弹出）。"""
    h, w = screen.shape[:2]
    patch = screen[int(h * 0.21) : int(h * 0.34), int(w * 0.015) : int(w * 0.095)]
    if patch.size == 0:
        return False
    white_ratio = float(np.mean(np.all(patch > 205, axis=2)))
    return white_ratio > 0.22


def _is_yellow_button(screen: np.ndarray, match: MatchResult) -> bool:
    """校验匹配到的「选择」按钮区域确实是黄色高亮按钮（排除灰底未选中提示条）。"""
    x1, y1, x2, y2 = match.box
    h, w = screen.shape[:2]
    patch = screen[max(0, y1) : min(h, y2), max(0, x1) : min(w, x2)]
    if patch.size == 0:
        return False
    mean_b, mean_g, mean_r = patch.mean(axis=(0, 1))
    return bool(mean_r > 185 and mean_g > 170 and mean_b < 140)


class PatrolFarmTask(BaseFarmTask):
    """3D 星宝农场全区域智能巡田（收菜 + 种菜 + 浇水闭环）。"""

    name = "patrol_farm"
    display_name = "全农田智能巡田（收菜/种菜/浇水）"

    def run(self, bot: "FarmBot") -> int:
        do_harvest = bool(self.cfg.get("do_harvest", True))
        do_plant = bool(self.cfg.get("do_plant", True))
        do_water = bool(self.cfg.get("do_water", True))
        seed_tpl = str(self.cfg.get("seed_template", "seed_huoyunxin")).strip()
        protect_list: List[str] = list(self.cfg.get("protect_templates", ["protect_bawanghua"]))
        edge_th = float(self.cfg.get("edge_threshold", 0.42))
        mode = str(self.cfg.get("patrol_mode", "calibrated_sweep")).lower().strip()

        rows = int(self.cfg.get("patrol_rows", 1))
        cols = int(self.cfg.get("patrol_cols", 3))
        if mode == "spot" or rows <= 0 or cols <= 0:
            return self._handle_current_plot(
                bot, do_harvest, do_plant, do_water, seed_tpl, protect_list, edge_th, require_card=False
            )

        if mode == "snake":
            return self._run_simple_snake(
                bot, rows, cols, do_harvest, do_plant, do_water, seed_tpl, protect_list, edge_th
            )

        w_slices: List[float] = list(
            self.cfg.get(
                "w_slices",
                [1.95, 2.45, 2.95, 3.45, 3.95, 4.45, 4.95, 5.45, 5.95, 6.40],
            )
        )
        a_steps = int(self.cfg.get("a_steps", 15))
        a_step_sec = float(self.cfg.get("a_step_sec", 0.36))

        total_actions = 0

        # 0. 在桥头原点一次性预装备目标种子，避免巡田途中反复开关养殖列表
        if do_plant and seed_tpl and not bot.dry_run:
            bot.reset_to_origin(cancel_hold=False)
            total_actions += self._ensure_seed_equipped(bot, seed_tpl, edge_th)

        # 1. 正向切片：从农田东侧边缘 (A=0) 向西横扫至西瓜屋前最西边缘 (A=5.0s)
        for idx, w_depth in enumerate(w_slices):
            if bot.should_stop:
                break
            logger.info("[全田扫描 正向切片 %d/%d] 深度 W=%.2fs", idx + 1, len(w_slices), w_depth)
            bot.reset_to_origin(cancel_hold=False)
            bot.move("up", 1.45)
            bot.move("left", 0.65)
            if w_depth > 1.45:
                bot.move("up", w_depth - 1.45)
            bot.move("right", 0.65)

            for step_i in range(a_steps):
                if bot.should_stop:
                    break
                total_actions += self._handle_current_plot(
                    bot, do_harvest, do_plant, do_water, seed_tpl, protect_list, edge_th, require_card=True
                )
                if step_i < a_steps - 1:
                    bot.move("left", a_step_sec, wait_after=True)

        # 2. 东侧右后角补扫：农田随深度向右偏转，从 A=0.65s 直达中后段后向右横跨至 D=+0.45s 覆盖最右边缘
        for corner_w in (4.15, 4.65, 5.15, 5.65, 6.10):
            if bot.should_stop:
                break
            logger.info("[全田扫描 右后边缘补扫] 深度 W=%.2fs", corner_w)
            bot.reset_to_origin(cancel_hold=False)
            bot.move("up", 1.45)
            bot.move("left", 0.65)
            bot.move("up", corner_w - 1.45)
            for _ in range(4):
                if bot.should_stop:
                    break
                total_actions += self._handle_current_plot(
                    bot, do_harvest, do_plant, do_water, seed_tpl, protect_list, edge_th, require_card=True
                )
                bot.move("right", 0.30, wait_after=True)
            if not bot.should_stop:
                total_actions += self._handle_current_plot(
                    bot, do_harvest, do_plant, do_water, seed_tpl, protect_list, edge_th, require_card=True
                )

        bot.reset_to_origin(cancel_hold=True)
        return total_actions

    def _ensure_seed_equipped(self, bot: "FarmBot", seed_tpl: str, edge_th: float) -> int:
        """在桥头确保手里已装备目标种子。"""
        screen = bot.screenshot()
        state = self._detect_action_state(bot, screen, edge_th)
        if state is not None and state.template_name == "action_seed_ready":
            logger.info("当前已手持种子，直接开始全田扫描。")
            return 0

        # 先向前迈入第一块农田使右下角清单自动切换回「作物」分类，再打开装备种子
        bot.move("up", 1.95)
        bot.move("left", 0.75)
        screen = bot.screenshot()
        h, w = screen.shape[:2]
        tx, ty = int(w * 0.90), int(h * 0.87)
        # 若第一块地恰好可收或可浇，先点完再打开清单，否则直接点右下角 R 清单小按钮 (0.968*W, 0.932*H 旁或主按钮)
        state = self._detect_action_state(bot, screen, edge_th)
        if state is not None and state.template_name == "action_harvest":
            if self._is_protected_crop(bot, screen, list(self.cfg.get("protect_templates", ["protect_bawanghua"]))) is None:
                bot.tap_match(state, wait_after=False)
                time.sleep(1.1)
        elif state is not None and state.template_name == "action_water":
            bot.tap_match(state, wait_after=False)
            time.sleep(0.5)

        logger.info("打开养殖列表预装备种子: %s", seed_tpl)
        bot.tap_point(tx, ty, label="打开养殖列表")
        return self._select_seed_only(bot, seed_tpl)

    def _select_seed_only(self, bot: "FarmBot", seed_tpl: str) -> int:
        """等待养殖列表渲染完成 -> 如在动物/水产标签则切回作物标签 -> 选中种子 -> 校验黄色【选择】确认。"""
        step_actions = 0
        time.sleep(0.85)
        screen = bot.screenshot()
        if bot.vision.find_one(screen, seed_tpl, threshold=0.78) is None:
            # 可能刚从牧场/鱼塘回来，默认停在动物或水产分页，点击右侧「作物」标签切回
            crops_tab = bot.vision.find_one(screen, "tab_crops", threshold=0.72)
            if crops_tab is not None:
                logger.info("切换养殖列表至【作物】分页。")
                bot.tap_match(crops_tab, wait_after=False)
                time.sleep(0.55)

        deadline = time.monotonic() + 2.2
        seed_match: Optional[MatchResult] = None
        while time.monotonic() < deadline:
            screen = bot.screenshot()
            seed_match = bot.vision.find_one(screen, seed_tpl, threshold=0.78)
            if seed_match is not None:
                break
            time.sleep(0.18)

        if seed_match is None:
            logger.warning("养殖列表中未找到指定种子模板 %s，尝试自动选择首个可用作物种子...", seed_tpl)
            h, w = screen.shape[:2]
            confirm_roi: ROI = (int(w * 0.65), int(h * 0.72), w, int(h * 0.90))
            for ry in (0.42, 0.59):
                for rx in (0.70, 0.79, 0.88):
                    bot.tap_point(int(w * rx), int(h * ry), label="备选作物种子")
                    time.sleep(0.45)
                    cur = bot.screenshot()
                    confirm = bot.vision.find_one(cur, "plant_confirm", threshold=0.76, roi=confirm_roi)
                    if confirm is not None and _is_yellow_button(cur, confirm):
                        bot.tap_match(confirm, wait_after=False)
                        time.sleep(0.55)
                        return 2
            bot.close_modals()
            return 0

        time.sleep(0.20)
        for _ in range(3):
            screen = bot.screenshot()
            h, w = screen.shape[:2]
            confirm_roi: ROI = (int(w * 0.65), int(h * 0.72), w, int(h * 0.90))
            seed_match = bot.vision.find_one(screen, seed_tpl, threshold=0.78)
            if seed_match is not None:
                logger.info("点击选中种子: %s", seed_tpl)
                bot.tap_match(seed_match, wait_after=False)
                step_actions += 1
                time.sleep(0.50)

            screen = bot.screenshot()
            confirm = bot.vision.find_one(screen, "plant_confirm", threshold=0.76, roi=confirm_roi)
            if confirm is not None and _is_yellow_button(screen, confirm):
                logger.info("检测到亮黄色【选择】按钮，点击确认装备种子。")
                bot.tap_match(confirm, wait_after=False)
                step_actions += 1
                time.sleep(0.55)
                return step_actions

        bot.close_modals()
        return step_actions

    def _run_simple_snake(
        self,
        bot: "FarmBot",
        rows: int,
        cols: int,
        do_harvest: bool,
        do_plant: bool,
        do_water: bool,
        seed_tpl: str,
        protect_list: List[str],
        edge_th: float,
    ) -> int:
        step_sec = float(self.cfg.get("step_duration_sec", 0.50))
        row_step_sec = float(self.cfg.get("row_step_duration_sec", 0.60))
        start_dir = str(self.cfg.get("start_direction", "right")).lower().strip()
        row_dir = str(self.cfg.get("row_direction", "up")).lower().strip()
        reverse_map = {"right": "left", "left": "right", "up": "down", "down": "up"}
        alt_dir = reverse_map.get(start_dir, "left")

        total = 0
        for r in range(rows):
            move_dir = start_dir if r % 2 == 0 else alt_dir
            for c in range(cols):
                total += self._handle_current_plot(
                    bot, do_harvest, do_plant, do_water, seed_tpl, protect_list, edge_th, require_card=False
                )
                if c < cols - 1:
                    bot.move(move_dir, duration_sec=step_sec)
            if r < rows - 1:
                bot.move(row_dir, duration_sec=row_step_sec)
        return total

    def _is_protected_crop(
        self, bot: "FarmBot", screen: np.ndarray, protect_list: List[str]
    ) -> Optional[str]:
        if not protect_list:
            return None
        card_roi = _info_card_roi(screen)
        for tpl in protect_list:
            if bot.vision.find_one(screen, tpl, threshold=0.80, roi=card_roi, edge=False) is not None:
                return tpl
        return None

    def _is_empty_plot_card(self, bot: "FarmBot", screen: np.ndarray) -> bool:
        card_roi = _info_card_roi(screen)
        return bot.vision.find_one(screen, "card_empty_plot", threshold=0.82, roi=card_roi) is not None

    @staticmethod
    def _detect_action_state(
        bot: "FarmBot", screen: np.ndarray, edge_th: float
    ) -> Optional[MatchResult]:
        roi = _action_button_roi(screen)
        return bot.vision.classify_best(
            screen, ACTION_CANDIDATES, threshold=edge_th, roi=roi, edge=True
        )

    def _wait_for_empty_or_state(self, bot: "FarmBot", timeout_sec: float = 1.3) -> np.ndarray:
        deadline = time.monotonic() + timeout_sec
        screen = bot.screenshot()
        while time.monotonic() < deadline:
            if self._is_empty_plot_card(bot, screen):
                return screen
            time.sleep(0.16)
            screen = bot.screenshot()
        return screen

    def _wait_for_water_state(
        self, bot: "FarmBot", edge_th: float, timeout_sec: float = 1.3
    ) -> Optional[MatchResult]:
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            screen = bot.screenshot()
            roi = _action_button_roi(screen)
            water = bot.vision.find_one(screen, "action_water", threshold=edge_th, roi=roi, edge=True)
            if water is not None:
                return water
            time.sleep(0.16)
        return None

    def _handle_current_plot(
        self,
        bot: "FarmBot",
        do_harvest: bool,
        do_plant: bool,
        do_water: bool,
        seed_tpl: str,
        protect_list: List[str],
        edge_th: float,
        require_card: bool = False,
    ) -> int:
        """对当前角色站立的地块执行完整闭环：收菜 -> 确认空地 -> 种菜 -> 确认干涸 -> 浇水。"""
        screen = bot.screenshot()
        if require_card and not _has_white_info_card(screen):
            return 0

        protected = self._is_protected_crop(bot, screen, protect_list)
        if protected:
            logger.info("检测到受保护的珍稀作物 (%s)，跳过该地块！", protected)
            return 0

        actions = 0
        harvested_here = False
        planted_here = False

        # 1. 收菜检查
        if do_harvest:
            state = self._detect_action_state(bot, screen, edge_th)
            if state is not None and state.template_name == "action_harvest":
                logger.info("识别到【成熟可收获】(置信度 %.2f)，点击收获。", state.score)
                bot.tap_match(state, wait_after=False)
                actions += 1
                harvested_here = True
                if bot.dry_run:
                    return actions
                screen = self._wait_for_empty_or_state(bot, timeout_sec=1.30)

        # 2. 种菜检查
        if do_plant:
            if harvested_here:
                screen = bot.screenshot()
            is_empty = self._is_empty_plot_card(bot, screen)
            state = self._detect_action_state(bot, screen, edge_th)

            if is_empty and state is not None and state.template_name == "action_seed_ready":
                logger.info("识别到【空地可种植】(已持种子)，一键播种。")
                bot.tap_match(state, wait_after=False)
                actions += 1
                planted_here = True
            elif state is not None and state.template_name == "action_plant_list":
                logger.info("识别到【空地可种植】(未持种子)，打开养殖列表装备并播种。")
                bot.tap_match(state, wait_after=False)
                actions += 1
                if not bot.dry_run:
                    actions += self._select_seed_only(bot, seed_tpl)
                    bot.tap_point(state.x, state.y, label="主按钮播种")
                    actions += 1
                    planted_here = True

        # 3. 浇水检查（采用多状态竞争分类确保真实处于水壶态，避免在已浇水地块上误触）
        if do_water:
            if planted_here and not bot.dry_run:
                water_match = self._wait_for_water_state(bot, edge_th, timeout_sec=1.30)
            else:
                screen = bot.screenshot()
                state = self._detect_action_state(bot, screen, edge_th)
                water_match = state if (state is not None and state.template_name == "action_water") else None

            if water_match is not None:
                logger.info("识别到【干涸可浇水】(置信度 %.2f)，点击水壶浇水。", water_match.score)
                bot.tap_match(water_match, wait_after=False)
                time.sleep(0.32)
                actions += 1

        return actions
