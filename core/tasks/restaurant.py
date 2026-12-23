"""星宝餐厅室内全自动经营任务（RestaurantTask）。

实机验证完整闭环机制：
1. 进餐厅：从中心木桥 R 复位 -> 沿西侧通道登上餐厅木露台，绕开门牌改名交互区，
   精准踏上两根蓝门柱正中央的蓝色门垫 -> 识别右下角进门按钮 (action_enter_door) 点击进入餐厅室内；
2. 收取离店收益：进门自动弹出『拜拜火锅的餐厅 — 这段时间餐厅获得的收入』结算框，
   等待金币跳字动画后点击黄色【确定】(restaurant_income_confirm)；
3. 选择食谱与补充食材/开始经营：
   - 室内按 R 复位到餐厅内门口 -> 走向左侧前台菜单电脑 (`up 0.45s -> left 1.35s`) -> 点击菜单按钮 (action_restaurant_menu) 打开『今日菜单』；
   - 若检测到菜品槽位未选满（存在空 `+` 槽位），自动打开编辑菜单补齐已解锁食谱并保存；
   - 检测右下角经营主按钮区：无论是『休息中』状态下的亮黄色【开始经营】(btn_restaurant_start)，
     还是『营业中』食材消耗后亮起的亮黄色【补充食材】(btn_restaurant_supplement)，
     只要通过亮黄色彩校验（食材不足/可补货），立即点击并在花费确认弹窗点击【确定】(popup_confirm)，确保食材时刻充足持续产出金币！
4. 安全出门回农场：关闭菜单界面 -> 室内 R 复位到门口 -> 向下走出门垫 (`down 1.35s`)，
   自动处理『场景内还有藏品未拾取，确定要离开吗？』确认框，等待转场加载完成后复位至农场中心木桥。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

import numpy as np

from core.vision import ROI, MatchResult
from .base import BaseFarmTask
from .patrol_farm import _action_button_roi, _is_yellow_button

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class RestaurantTask(BaseFarmTask):
    """星宝餐厅进店收币、食谱检查、添加食材/开始经营与出门闭环任务。"""

    name = "restaurant"
    display_name = "星宝餐厅室内经营（食谱/补食材/收币/出门）"

    def run(self, bot: "FarmBot") -> int:
        navigate = bool(self.cfg.get("navigate_from_origin", True))
        auto_supplement = bool(self.cfg.get("auto_supplement_ingredients", True))
        auto_fill_recipes = bool(self.cfg.get("auto_fill_recipes", True))
        edge_th = float(self.cfg.get("edge_threshold", 0.38))

        actions = 0
        if navigate:
            if not self._navigate_and_enter_restaurant(bot, edge_th):
                logger.warning("未能进入星宝餐厅室内，安全复位至农场中心木桥。")
                bot.close_modals()
                bot.reset_to_origin(cancel_hold=False)
                return 0
            actions += 1

        try:
            # 1. 处理进门自动弹出的离店金币收益结算弹窗
            actions += self._claim_offline_income(bot)

            # 2. 室内按 R 复位至餐厅门口，前往左侧前台菜单电脑打开『今日菜单』
            bot.trigger_r_reset()
            bot.move("up", 0.45)
            bot.move("left", 1.35)
            bot.sleep(0.4)

            screen = bot.screenshot()
            h, w = screen.shape[:2]
            menu_btn = bot.vision.find_one(
                screen, "action_restaurant_menu", threshold=edge_th, roi=_action_button_roi(screen), edge=True
            )
            if menu_btn is not None:
                logger.info("识别到前台【餐厅菜单电脑】(置信度 %.2f)，打开今日菜单。", menu_btn.score)
                bot.tap_match(menu_btn, wait_after=False)
            else:
                bot.tap_point(int(w * 0.90), int(h * 0.87), label="打开今日菜单")
            actions += 1
            time.sleep(1.0)

            # 3. 检查食谱槽位并在休息中/缺食材时点击【开始经营】或【补充食材】
            if not bot.dry_run:
                if auto_fill_recipes:
                    actions += self._ensure_recipes_selected(bot)
                if auto_supplement:
                    actions += self._start_or_supplement_ingredients(bot)

            bot.close_modals()
        finally:
            if navigate:
                bot.exit_interior_room(room_name="星宝餐厅")

        return actions

    def _navigate_and_enter_restaurant(self, bot: "FarmBot", edge_th: float) -> bool:
        """从农场中心木桥出发，登上餐厅木露台并踏上两根蓝门柱中间的蓝色门垫点击进门（支持一次自动复位重试）。"""
        for attempt in range(2):
            logger.info("复位至中心桥原点并前往西侧【星宝餐厅】大门 (尝试 %d/2)...", attempt + 1)
            bot.reset_to_origin(cancel_hold=(attempt == 0))
            bot.move("up", 1.45)
            bot.move("left", 2.65)
            bot.move("up", 0.75)
            bot.move("left", 1.55)
            bot.move("up", 0.85)
            bot.move("left", 1.60)
            bot.move("up", 0.75)
            bot.move("down", 0.38)
            bot.move("left", 0.42)
            bot.move("up", 0.55)
            time.sleep(0.45)

            if bot.dry_run:
                logger.info("[模拟运行 DRY-RUN] 已抵达星宝餐厅门垫，计划点击进门。")
                return True

            # 查找右下角开门进入按钮 (action_enter_door)，覆盖门柱前后左右的二维微步校准
            nudges = [
                (None, 0.0),
                ("left", 0.24),
                ("right", 0.44),
                ("down", 0.42),
                ("left", 0.30),
                ("up", 0.38),
            ]
            for direction, dur in nudges:
                if direction is not None:
                    bot.move(direction, dur)
                    time.sleep(0.32)
                scr = bot.screenshot()
                door_btn = bot.vision.find_one(
                    scr, "action_enter_door", threshold=edge_th, roi=_action_button_roi(scr), edge=True
                )
                if door_btn is not None:
                    logger.info("识别到星宝餐厅【进门按钮】(置信度 %.2f)，点击进入餐厅室内！", door_btn.score)
                    bot.tap_match(door_btn, wait_after=False)
                    time.sleep(0.95)
                    scr_c = bot.screenshot()
                    h_c, w_c = scr_c.shape[:2]
                    c_roi: ROI = (int(w_c * 0.48), int(h_c * 0.52), int(w_c * 0.68), int(h_c * 0.70))
                    c_btn = bot.vision.find_one(scr_c, "popup_confirm", threshold=0.75, roi=c_roi)
                    if c_btn is not None and _is_yellow_button(scr_c, c_btn):
                        logger.info("进餐厅时检测到『场景内还有藏品未拾取』提示，点击【确定】进入餐厅！")
                        bot.tap_match(c_btn, wait_after=False)
                    time.sleep(4.6)
                    if bot.is_indoors():
                        return True

        return False

    def _claim_offline_income(self, bot: "FarmBot") -> int:
        """检查并确认进门弹出的『这段时间餐厅获得的收入』结算框。"""
        if bot.dry_run:
            return 0
        deadline = time.monotonic() + 2.4
        while time.monotonic() < deadline:
            scr = bot.screenshot()
            h, w = scr.shape[:2]
            roi: ROI = (int(w * 0.38), int(h * 0.62), int(w * 0.62), int(h * 0.82))
            btn = bot.vision.find_one(scr, "restaurant_income_confirm", threshold=0.76, roi=roi)
            if btn is not None and _is_yellow_button(scr, btn):
                # 等待金币飞入计数动画稳定后再点击确定
                time.sleep(0.65)
                logger.info("收取星宝餐厅离店金币与经验收益，点击【确定】。")
                bot.tap_match(btn, wait_after=False)
                time.sleep(0.75)
                return 1
            time.sleep(0.3)
        return 0

    def _ensure_recipes_selected(self, bot: "FarmBot") -> int:
        """若今日菜单存在空置菜品槽位（白色底盘中央带灰色 + 号），自动进入编辑选满食谱并保存。"""
        scr = bot.screenshot()
        h, w = scr.shape[:2]
        # 检查第 1 个食谱槽位 (0.766*W, 0.365*H) 是否几乎全白空槽（已选菜品会有彩色食物图标）
        slot1 = scr[int(h * 0.335) : int(h * 0.395), int(w * 0.748) : int(w * 0.786)]
        if slot1.size == 0:
            return 0
        color_std = float(slot1.std())
        if color_std > 22.0:
            # 已有彩色食谱配置（如 5/5 满配菜单），无需改动玩家精心搭配的食谱组合
            return 0

        logger.info("检测到今日菜单食谱槽位为空，尝试自动点选已解锁食谱并保存...")
        actions = 0
        # 点击左侧食谱列表前 5 个候选菜品槽位（左侧食谱书展开后位于画面左中区域）
        for rx, ry in ((0.22, 0.34), (0.34, 0.34), (0.46, 0.34), (0.22, 0.52), (0.34, 0.52)):
            bot.tap_point(int(w * rx), int(h * ry), label="选择食谱槽位")
            actions += 1
            time.sleep(0.35)

        # 点击菜单面板上的【保存】按钮 (0.873*W, 0.573*H)
        bot.tap_point(int(w * 0.873), int(h * 0.573), label="保存菜单食谱")
        actions += 1
        time.sleep(0.6)
        return actions

    def _start_or_supplement_ingredients(self, bot: "FarmBot") -> int:
        """在『今日菜单』面板右下角检测亮黄色的【开始经营】或【补充食材】按钮并确认补满 24h 备菜食材。"""
        scr = bot.screenshot()
        h, w = scr.shape[:2]
        btn_roi: ROI = (int(w * 0.73), int(h * 0.75), int(w * 0.96), int(h * 0.92))

        target_match: MatchResult | None = None
        for tpl in ("btn_restaurant_start", "btn_restaurant_supplement"):
            m = bot.vision.find_one(scr, tpl, threshold=0.74, roi=btn_roi)
            if m is not None and _is_yellow_button(scr, m):
                target_match = m
                break

        # 色彩兜底：若模板因微小字号差异未命中，但该主按钮区呈现标准亮黄色（非满食材灰色），同样触发点击
        if target_match is None:
            patch = scr[int(h * 0.795) : int(h * 0.840), int(w * 0.790) : int(w * 0.885)]
            if patch.size > 0:
                mean_b, mean_g, mean_r = patch.mean(axis=(0, 1))
                if mean_r > 195 and mean_g > 180 and mean_b < 130:
                    target_match = MatchResult(
                        "restaurant_yellow_action",
                        int(w * 0.836),
                        int(h * 0.818),
                        int(w * 0.12),
                        int(h * 0.05),
                        0.90,
                    )

        if target_match is None:
            logger.info("星宝餐厅当前处于【营业中】且食材充足，无需补充食材。")
            return 0

        logger.info("检测到餐厅需要开启经营或补充食材 (%s)，点击执行备菜！", target_match.template_name)
        bot.tap_match(target_match, wait_after=False)
        actions = 1
        time.sleep(0.75)

        # 在弹出的『是否花费 xxx 开始经营/补充食材？』对话框中点击亮黄色【确定】(popup_confirm)
        confirm_scr = bot.screenshot()
        confirm_roi: ROI = (int(w * 0.48), int(h * 0.52), int(w * 0.68), int(h * 0.70))
        confirm = bot.vision.find_one(confirm_scr, "popup_confirm", threshold=0.74, roi=confirm_roi)
        if confirm is not None and _is_yellow_button(confirm_scr, confirm):
            logger.info("确认花费备菜成本补满食材并开始经营！")
            bot.tap_match(confirm, wait_after=False)
            actions += 1
            time.sleep(0.9)

        return actions
