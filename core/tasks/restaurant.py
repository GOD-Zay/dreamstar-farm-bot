"""星宝餐厅室内全自动经营与贵宾接待任务（RestaurantTask）。

实机验证完整闭环机制：
1. 进餐厅：从中心木桥 R 复位 -> 沿西侧通道拾级登上弧形木楼梯与斜向木露台，绕开门牌改名交互区，
   精准踏上两根蓝门柱正中央的蓝色门垫 -> 识别右下角进门按钮 (`action_enter_door`) 点击进入餐厅室内；
2. 收取离店收益：进门自动弹出『***的餐厅 — 这段时间餐厅获得的收入』结算框，
   等待金币跳字动画后点击黄色【确定】(`restaurant_income_confirm`)；
3. 选择食谱与补充食材/开始经营：
   - 室内按 R 复位到餐厅内门口 -> 走向左侧前台菜单电脑 (`up 0.45s -> left 1.35s`) -> 点击菜单按钮 (`action_restaurant_menu`) 打开『今日菜单』；
   - 若检测到菜品槽位未选满（存在空 `+` 槽位），自动打开编辑菜单补齐已解锁食谱并保存；
   - 检测右下角经营主按钮区：无论是『休息中』状态下的亮黄色【开始经营】(`btn_restaurant_start`)，
     还是『营业中』食材消耗后亮起的亮黄色【补充食材】(`btn_restaurant_supplement`)，
     只要通过亮黄色彩校验（食材不足/可补货），立即点击并在花费确认弹窗点击【确定】(`popup_confirm`)，确保处于【营业中】且食材充足！
4. 自动接待门口红毯排队贵宾（`auto_receive_guests: true`，单客高额金币收益）：
   - 确认餐厅处于【营业中】后，室内按 R 复位至入口红毯右端，沿红毯向左逐位巡检排队的皇冠贵宾；
   - 识别右下角迎宾鞠躬 `Q` 按钮 (`btn_receive_guest_q`) 与左上角贵宾卡橙红倒计时条（区分『可被邀请』与『等位中...』），
     逐一按 `Q` 邀请全部排队贵宾落座用餐并秒领高额邀请金币；
5. 接待后自动继续邀请新嘉宾预约（`auto_invite_new_guests: true`）：
   - 接待完红毯排队贵宾后，在入口红毯点击右下角手机预约主按钮打开『预约』面板；
   - 自动识别『预约单 / 已预约』双标签状态，若当前无准备中的预约团，按配置档位（默认最高收益档）点击亮黄色【接受预约】(`btn_rest_accept_booking`)，确保下一批皇冠贵宾源源不断到访；
6. 安全出门回农场：室内 R 复位到门口 -> 向下走出门垫 (`down 1.35s`)，
   自动处理『场景内还有藏品未拾取，确定要离开吗？』确认框，等待转场加载完成后复位至农场中心木桥。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

import numpy as np

from core.vision import ROI, MatchResult
from .base import BaseFarmTask, _action_button_roi, _is_yellow_button

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class RestaurantTask(BaseFarmTask):
    """星宝餐厅进店收币、食谱检查、补满食材/开始经营、自动接待红毯贵宾与出门闭环任务。"""

    name = "restaurant"
    display_name = "星宝餐厅室内经营（收币/补食材/接待贵宾/新预约/出门）"

    def run(self, bot: "FarmBot") -> int:
        navigate = bool(self.cfg.get("navigate_from_origin", True))
        auto_supplement = bool(self.cfg.get("auto_supplement_ingredients", True))
        auto_fill_recipes = bool(self.cfg.get("auto_fill_recipes", True))
        auto_receive_guests = bool(self.cfg.get("auto_receive_guests", True))
        auto_invite_new_guests = bool(self.cfg.get("auto_invite_new_guests", True))
        booking_preference = str(self.cfg.get("booking_preference", "highest")).lower()
        edge_th = float(self.cfg.get("edge_threshold", 0.33))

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

            # 2. 室内按 R 复位至餐厅门口，前往左侧前台菜单电脑打开『今日菜单』开启营业/补满食材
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

            # 4. 在餐厅【营业中】状态下，自动沿入口红毯接待全部排队皇冠贵宾
            if auto_receive_guests:
                actions += self._receive_vip_guests(bot)

            # 5. 接待完红毯贵宾后，打开『预约』面板继续接受新的嘉宾预约单
            if auto_invite_new_guests:
                actions += self._accept_new_vip_bookings(bot, preference=booking_preference)
        finally:
            if navigate:
                bot.exit_interior_room(room_name="星宝餐厅")

        return actions

    def _navigate_and_enter_restaurant(self, bot: "FarmBot", edge_th: float) -> bool:
        """从农场中心木桥出发，拾级登上餐厅弧形木楼梯与木露台，踏上两根蓝门柱中央的蓝色门垫点击进门。"""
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
            # 对准弧形木楼梯中线拾级而上，再沿斜向木露台踏入两根蓝门柱中央的蓝色门垫
            bot.move("right", 0.48)
            bot.move("up", 0.98)
            bot.move("left", 1.55)
            bot.move("down", 0.32)
            bot.move("up", 0.48)
            time.sleep(0.45)

            if bot.dry_run:
                logger.info("[模拟运行 DRY-RUN] 已抵达星宝餐厅门垫，计划点击进门。")
                return True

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
                    scr, "action_enter_door", threshold=min(edge_th, 0.33), roi=_action_button_roi(scr), edge=True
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
        slot1 = scr[int(h * 0.335) : int(h * 0.395), int(w * 0.748) : int(w * 0.786)]
        if slot1.size == 0:
            return 0
        color_std = float(slot1.std())
        if color_std > 22.0:
            return 0

        logger.info("检测到今日菜单食谱槽位为空，尝试自动点选已解锁食谱并保存...")
        actions = 0
        for rx, ry in ((0.22, 0.34), (0.34, 0.34), (0.46, 0.34), (0.22, 0.52), (0.34, 0.52)):
            bot.tap_point(int(w * rx), int(h * ry), label="选择食谱槽位")
            actions += 1
            time.sleep(0.35)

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

        confirm_scr = bot.screenshot()
        confirm_roi: ROI = (int(w * 0.48), int(h * 0.52), int(w * 0.68), int(h * 0.70))
        confirm = bot.vision.find_one(confirm_scr, "popup_confirm", threshold=0.74, roi=confirm_roi)
        if confirm is not None and _is_yellow_button(confirm_scr, confirm):
            logger.info("确认花费备菜成本补满食材并开始经营！")
            bot.tap_match(confirm, wait_after=False)
            actions += 1
            time.sleep(0.9)

        return actions

    @staticmethod
    def _has_uninvited_guest_bar(screen: np.ndarray) -> bool:
        """检测左上角贵宾信息卡下方是否存在『可被其他人邀请』珊瑚红倒计时条（已邀请变为灰色『等位中...』后该红条立即消失）。"""
        h, w = screen.shape[:2]
        patch = screen[int(h * 0.335) : int(h * 0.382), int(w * 0.025) : int(w * 0.104)]
        if patch.size == 0:
            return False
        b = patch[:, :, 0].astype(np.int32)
        g = patch[:, :, 1].astype(np.int32)
        r = patch[:, :, 2].astype(np.int32)
        coral_red = float(np.mean((r > 180) & (r - g > 50) & (r - b > 60)))
        return coral_red > 0.025

    def _receive_vip_guests(self, bot: "FarmBot") -> int:
        """从餐厅室内门口按 R 复位出发，沿左侧迎宾红毯逐位按 Q 接待排队皇冠贵宾落座用餐。"""
        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划沿餐厅入口红毯自动接待排队贵宾。")
            return 1

        logger.info("[星宝餐厅 · 接待客人] 复位至入口红毯右端，巡检并接待排队贵宾...")
        bot.trigger_r_reset()
        invited = 0

        carpet_steps = (
            ("left", 0.40),
            ("left", 0.38),
            ("left", 0.38),
            ("left", 0.38),
            ("left", 0.34),
            ("right", 0.48),
            ("right", 0.48),
        )
        for move_dir, move_sec in carpet_steps:
            if bot.should_stop:
                break
            bot.move(move_dir, move_sec)
            time.sleep(0.28)

            # 同一红毯站位若有相邻两位未接待贵宾，最多连续按 Q 两次
            for _ in range(2):
                if bot.should_stop:
                    break
                scr = bot.screenshot()
                h, w = scr.shape[:2]
                q_roi: ROI = (int(w * 0.76), int(h * 0.66), int(w * 0.88), int(h * 0.85))
                guest_q = bot.vision.find_one(
                    scr, "btn_receive_guest_q", threshold=0.55, roi=q_roi, edge=True
                )
                if guest_q is None:
                    break
                if not self._has_uninvited_guest_bar(scr):
                    # 当前选中的贵宾已是『等位中...』正在走向餐桌，继续横移检查下一位
                    break

                logger.info(
                    "[星宝餐厅 · 接待客人] 识别到待接待红毯贵宾 (Q钮置信度=%.2f)，按 Q 邀请落座用餐！",
                    guest_q.score,
                )
                bot._trigger_q(scr)
                invited += 1
                time.sleep(0.80)
                if not bot.is_main_hud_visible():
                    bot.close_modals(max_attempts=2)

        if invited > 0:
            logger.info("[星宝餐厅 · 接待客人] 本轮共成功接待 %d 位红毯贵宾落座用餐！", invited)
        else:
            logger.info("[星宝餐厅 · 接待客人] 当前红毯暂无待接待的新贵宾。")
        return invited

    def _accept_new_vip_bookings(self, bot: "FarmBot", preference: str = "highest") -> int:
        """在入口红毯打开『预约』面板，若当前无准备中的贵宾团则自动点击【接受预约】邀请新嘉宾到访。"""
        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划打开星宝餐厅『预约单』自动接受新嘉宾预约。")
            return 1

        logger.info("[星宝餐厅 · 嘉宾预约] 复位至入口红毯打开『预约』面板检查可接预约单...")
        bot.trigger_r_reset()
        bot.move("left", 0.45)
        time.sleep(0.35)

        scr0 = bot.screenshot()
        h, w = scr0.shape[:2]
        bot.tap_point(int(w * 0.90), int(h * 0.87), label="打开贵宾预约面板")
        time.sleep(0.95)

        booking_roi: ROI = (int(w * 0.80), int(h * 0.23), int(w * 0.99), int(h * 0.82))
        confirm_roi: ROI = (int(w * 0.35), int(h * 0.45), int(w * 0.72), int(h * 0.75))
        booked = 0

        for round_idx in range(4):
            if bot.should_stop:
                break
            scr = bot.screenshot()
            matches = bot.vision.find_all(
                scr, "btn_rest_accept_booking", threshold=0.78, roi=booking_roi
            )
            yellow_btns = [m for m in matches if _is_yellow_button(scr, m)]

            # 若已有预约准备中，面板默认停在『已预约』页签；首轮额外切一次左侧『预约单』页签确认是否还有空闲预约槽位
            if not yellow_btns and round_idx == 0:
                bot.tap_point(int(w * 0.768), int(h * 0.210), label="切换预约单页签")
                time.sleep(0.65)
                scr = bot.screenshot()
                matches = bot.vision.find_all(
                    scr, "btn_rest_accept_booking", threshold=0.78, roi=booking_roi
                )
                yellow_btns = [m for m in matches if _is_yellow_button(scr, m)]

            if not yellow_btns:
                if booked == 0:
                    logger.info("[星宝餐厅 · 嘉宾预约] 当前已有贵宾预约团准备中（暂无空闲新预约槽位）。")
                break

            yellow_btns.sort(key=lambda m: m.y)
            if preference in ("fastest", "1h"):
                target_btn = yellow_btns[0]
            elif preference in ("balanced", "8h"):
                target_btn = yellow_btns[min(1, len(yellow_btns) - 1)]
            elif preference == "16h":
                target_btn = yellow_btns[min(2, len(yellow_btns) - 1)]
            else:
                target_btn = yellow_btns[-1]

            logger.info(
                "[星宝餐厅 · 嘉宾预约] 识别到 %d 个可接预约档位，点击【接受预约】(y=%d, 置信度=%.2f, 策略=%s)！",
                len(yellow_btns),
                target_btn.y,
                target_btn.score,
                preference,
            )
            bot.tap_match(target_btn, wait_after=False)
            booked += 1
            time.sleep(0.85)

            scr_after = bot.screenshot()
            c_btn = bot.vision.find_one(scr_after, "popup_confirm", threshold=0.74, roi=confirm_roi)
            if c_btn is not None and _is_yellow_button(scr_after, c_btn):
                bot.tap_match(c_btn, wait_after=False)
                time.sleep(0.75)

            # 接单成功后游戏会自动关闭预约弹窗回到主界面 HUD
            if bot.is_main_hud_visible():
                break

        bot.close_modals()
        if booked > 0:
            logger.info("[星宝餐厅 · 嘉宾预约] 成功接受 %d 单新贵宾预约，等待准备完成后即可在红毯接待！", booked)
        return booked
