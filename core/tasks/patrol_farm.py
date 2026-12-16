"""3D 星宝农场智能巡田一条龙任务（PatrolFarmTask）。

基于《元梦之星》PC/移动端真实的 3D 星宝农场交互机制设计：
- 角色站在任意地块上时，右下角「智能主交互大圆按钮」会实时反映脚下地块状态：
  1. 成熟可收  -> 显示「收获菜篮子」(action_harvest)
  2. 空地可种  -> 显示「手持种子袋」(action_seed_ready) 或「养殖列表入口」(action_plant_list)
  3. 干涸可浇  -> 显示「水壶」(action_water)
- 由于右下角按钮是半透明叠加在动态 3D 农田背景上，本任务采用 Canny 边缘竞争分类（classify_best），
  彻底免疫背景颜色变化。
- 支持：
  * 珍稀/仙品作物保护（protect_templates，识别到左上角对应作物卡片时自动跳过不误收）
  * 单格闭环处理：收菜 -> 种菜（支持手持直种 & 自动打开养殖列表选种子）-> 浇水
  * 可配置蛇形步进路径（rows x cols）自动走遍整片农田
"""

from __future__ import annotations

import logging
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
    """按画面比例计算右下角主交互大圆按钮 ROI，适配不同分辨率。"""
    h, w = screen.shape[:2]
    return (int(w * 0.78), int(h * 0.68), w, h)


def _info_card_roi(screen: np.ndarray) -> ROI:
    """按画面比例计算左上角地块/作物信息卡 ROI。"""
    h, w = screen.shape[:2]
    return (0, int(h * 0.14), int(w * 0.25), int(h * 0.45))


class PatrolFarmTask(BaseFarmTask):
    """3D 星宝农场智能巡田（收菜 + 种菜 + 浇水一条龙）。"""

    name = "patrol_farm"
    display_name = "智能巡田一条龙（收菜/种菜/浇水）"

    def run(self, bot: "FarmBot") -> int:
        do_harvest = bool(self.cfg.get("do_harvest", True))
        do_plant = bool(self.cfg.get("do_plant", True))
        do_water = bool(self.cfg.get("do_water", True))
        seed_tpl = str(self.cfg.get("seed_template", "seed_huoyunxin")).strip()
        protect_list: List[str] = list(self.cfg.get("protect_templates", ["protect_bawanghua"]))
        edge_th = float(self.cfg.get("edge_threshold", 0.30))

        rows = int(self.cfg.get("patrol_rows", 1))
        cols = int(self.cfg.get("patrol_cols", 3))
        step_sec = float(self.cfg.get("step_duration_sec", 0.55))
        row_step_sec = float(self.cfg.get("row_step_duration_sec", 0.65))
        start_dir = str(self.cfg.get("start_direction", "right")).lower().strip()
        row_dir = str(self.cfg.get("row_direction", "up")).lower().strip()

        total_actions = 0

        if rows <= 0 or cols <= 0:
            return self._handle_current_plot(
                bot, do_harvest, do_plant, do_water, seed_tpl, protect_list, edge_th
            )

        reverse_map = {"right": "left", "left": "right", "up": "down", "down": "up"}
        alt_dir = reverse_map.get(start_dir, "left")

        for r in range(rows):
            move_dir = start_dir if r % 2 == 0 else alt_dir
            for c in range(cols):
                total_actions += self._handle_current_plot(
                    bot, do_harvest, do_plant, do_water, seed_tpl, protect_list, edge_th
                )
                if c < cols - 1:
                    bot.move(move_dir, duration_sec=step_sec)
            if r < rows - 1:
                bot.move(row_dir, duration_sec=row_step_sec)

        return total_actions

    def _is_protected_crop(
        self, bot: "FarmBot", screen: np.ndarray, protect_list: List[str]
    ) -> Optional[str]:
        """检查左上角作物信息卡是否命中受保护的珍稀/仙品作物模板。"""
        if not protect_list:
            return None
        card_roi = _info_card_roi(screen)
        for tpl in protect_list:
            if bot.vision.find_one(screen, tpl, threshold=0.80, roi=card_roi, edge=False) is not None:
                return tpl
        return None

    @staticmethod
    def _detect_action_state(
        bot: "FarmBot", screen: np.ndarray, edge_th: float
    ) -> Optional[MatchResult]:
        roi = _action_button_roi(screen)
        return bot.vision.classify_best(
            screen, ACTION_CANDIDATES, threshold=edge_th, roi=roi, edge=True
        )

    def _handle_current_plot(
        self,
        bot: "FarmBot",
        do_harvest: bool,
        do_plant: bool,
        do_water: bool,
        seed_tpl: str,
        protect_list: List[str],
        edge_th: float,
    ) -> int:
        """对当前角色站立的地块执行完整状态机：收菜 -> 种菜 -> 浇水。"""
        actions = 0
        harvested_here = False

        # 1. 收菜检查
        if do_harvest:
            screen = bot.screenshot()
            state = self._detect_action_state(bot, screen, edge_th)
            if state is not None and state.template_name == "action_harvest":
                protected = self._is_protected_crop(bot, screen, protect_list)
                if protected:
                    logger.info("检测到受保护的珍稀作物 (%s)，跳过收获！", protected)
                    return actions
                logger.info("识别到【成熟可收获】状态 (边缘置信度 %.2f)，点击收获。", state.score)
                bot.tap_match(state)
                bot.sleep(0.35)
                actions += 1
                harvested_here = True
                self._dismiss_popups(bot)

        # 2. 种菜检查
        if do_plant:
            screen = bot.screenshot()
            state = self._detect_action_state(bot, screen, edge_th)
            if state is not None and state.template_name == "action_plant_list":
                logger.info("识别到【空地可种植】(边缘置信度 %.2f)，打开养殖列表选择种子 (%s)。", state.score, seed_tpl)
                bot.tap_match(state)
                actions += 1
                actions += self._select_seed_and_plant(bot, seed_tpl, state.x, state.y)
            elif state is not None and state.template_name == "action_seed_ready":
                # 手持种子时，如果刚刚收获了当前地块，或者确认不是受保护作物，点击尝试种下
                if harvested_here or self._is_protected_crop(bot, screen, protect_list) is None:
                    logger.info("手持种子就绪 (边缘置信度 %.2f)，点击主按钮直接种植。", state.score)
                    bot.tap_match(state)
                    bot.sleep(0.35)
                    actions += 1

        # 3. 浇水检查
        if do_water:
            screen = bot.screenshot()
            state = self._detect_action_state(bot, screen, edge_th)
            if state is not None and state.template_name == "action_water":
                logger.info("识别到【干涸可浇水】状态 (边缘置信度 %.2f)，点击水壶浇水。", state.score)
                bot.tap_match(state)
                actions += 1

        return actions

    def _select_seed_and_plant(
        self, bot: "FarmBot", seed_tpl: str, action_x: int, action_y: int
    ) -> int:
        """在打开的「养殖列表」中选择指定种子 -> 点击黄色「选择」-> 点击主按钮种下。"""
        step_actions = 0
        screen = bot.screenshot()

        if seed_tpl:
            seed = bot.vision.find_one(screen, seed_tpl, threshold=0.78)
            if seed is not None:
                logger.info("选中种子: %s", seed_tpl)
                bot.tap_match(seed)
                step_actions += 1
                screen = bot.screenshot()

        confirm = bot.vision.find_one(screen, "plant_confirm", threshold=0.78)
        if confirm is not None:
            logger.info("点击【选择】确认手持种子。")
            bot.tap_match(confirm)
            step_actions += 1
            bot.tap_point(action_x, action_y, label="主按钮种植")
            bot.sleep()
            step_actions += 1

        return step_actions

    @staticmethod
    def _dismiss_popups(bot: "FarmBot") -> None:
        screen = bot.screenshot()
        for tpl in ("popup_confirm", "popup_close"):
            found = bot.vision.find_one(screen, tpl)
            if found is not None:
                bot.tap_match(found)
                break
