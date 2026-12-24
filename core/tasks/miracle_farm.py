"""奇迹农场全自动进图、收菜、卖菜与返回星宝农场闭环任务（MiracleFarmTask）。

实机验证完整闭环机制：
1. 进入奇迹农场：
   - 从星宝农场中心木桥按 R 复位 -> 向南半步绕开木桥右侧木箱与随行伙伴，沿开阔沙滩向右直达奇迹农场蓝色菱形传送门 (`down 0.60s -> right 4.10s -> up 0.60s`)；
   - 识别右下角进门按钮 (`action_enter_door`) 点击传送（兼容户外未拾取藏品二次确认框，内置 `Esc -> 奇迹农场` 兜底通道），等待子世界加载完成并自动领取/关闭欢迎弹窗；
2. 奇迹农场双重自动收菜 (`do_harvest: true`)：
   - 机制 A（小旋风全图秒收）：按 R 回到个人奇迹农场花朵底座原点 -> 向左走到『小旋风』机器人旁 (`left 1.00s -> up 0.40s`) -> 按 Q 触发小旋风一键收获全图全部成熟果实（每日 3 次免费）；
   - 机制 B（田间持续自动采摘巡收）：按 R 回花朵底座 -> 步入农田 (`up 1.95s`) -> 按 Q 开启『自动采摘中...』连收状态 -> 按多排蛇形轨迹巡游个人奇迹农场 12 块田地，即使小旋风免费次数耗尽也能零成本收空全田成熟变异果实！
3. 奇迹农场自动卖菜 (`do_sell: true`)：
   - 按 R 回花朵底座并清理新果实解锁弹窗 -> 打开右上角『仓库』(快捷键 B，默认直达『果实』分类)；
   - 点击底部绿色【批量出售】(`btn_mf_batch_sell`) -> 自动检查左侧『全部』勾选框状态（若未勾选则自动勾选，已锁定的珍稀果实受游戏锁保护不会被售出）-> 点击亮黄色【出售】(`btn_warehouse_sell_confirm`) 并确认二次弹窗；
4. 安全返回星宝农场：
   - 点击右上角『Esc 更多玩法』-> 选择【星宝农场】(`btn_goto_star_farm`) 传送回主农场中心木桥，无缝衔接后续任务或温泉挂机。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

import numpy as np

from core.vision import ROI
from .base import BaseFarmTask
from .patrol_farm import _action_button_roi, _is_yellow_button

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class MiracleFarmTask(BaseFarmTask):
    """奇迹农场自动进图、收菜、卖菜与返回星宝农场闭环任务。"""

    name = "miracle_farm"
    display_name = "奇迹农场自动收菜与卖菜（自动进出）"

    def run(self, bot: "FarmBot") -> int:
        navigate = bool(self.cfg.get("navigate_from_origin", True))
        do_harvest = bool(self.cfg.get("do_harvest", True))
        do_sell = bool(self.cfg.get("do_sell", True))
        use_robot = bool(self.cfg.get("use_whirlwind_robot", True))
        patrol_rows = int(self.cfg.get("patrol_rows", 3))
        edge_th = float(self.cfg.get("edge_threshold", 0.36))

        actions = 0
        if navigate:
            if not self._enter_miracle_farm(bot, edge_th):
                logger.warning("未能进入奇迹农场，安全复位至星宝农场中心木桥。")
                bot.close_modals()
                bot.reset_to_origin(cancel_hold=False)
                return 0
            actions += 1

        try:
            self._clear_miracle_popups(bot)

            if do_harvest and not bot.should_stop:
                if use_robot:
                    actions += self._harvest_via_whirlwind_robot(bot)
                if not bot.should_stop and patrol_rows > 0:
                    actions += self._harvest_via_field_patrol(bot, rows=patrol_rows)

            if do_sell and not bot.should_stop:
                actions += self._sell_harvested_fruits(bot)
        finally:
            if navigate:
                bot.exit_miracle_farm()

        return actions

    def _enter_miracle_farm(self, bot: "FarmBot", edge_th: float) -> bool:
        """从星宝农场中心起始点向右沿开阔沙滩走到奇迹农场传送门并进入。"""
        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划从起始点向右进入奇迹农场。")
            return True

        if bot.is_in_miracle_farm():
            logger.info("当前已处于【奇迹农场】内部。")
            return True

        logger.info("复位至起始木桥并向右前往【奇迹农场】传送门...")
        bot.reset_to_origin(cancel_hold=True)
        # 先向南微绕 0.60s 避开桥右木箱与随行伙伴，沿无障碍沙滩向右直抵传送门
        bot.move("down", 0.60)
        bot.move("right", 4.10)
        bot.move("up", 0.60)
        time.sleep(0.45)

        for direction, dur in ((None, 0.0), ("right", 0.35), ("left", 0.55), ("up", 0.35)):
            if direction is not None:
                bot.move(direction, dur)
                time.sleep(0.30)
            scr = bot.screenshot()
            door_btn = bot.vision.find_one(
                scr, "action_enter_door", threshold=edge_th, roi=_action_button_roi(scr), edge=True
            )
            if door_btn is not None:
                logger.info("识别到奇迹农场【传送门进入按钮】(置信度 %.2f)，点击进入奇迹农场！", door_btn.score)
                bot.tap_match(door_btn, wait_after=False)
                time.sleep(1.0)
                self._confirm_popup_if_yellow(bot)
                if self._wait_until_in_miracle_farm(bot, timeout_sec=10.0):
                    return True

        # 兜底方案：通过右上角 Esc 传送菜单点击『奇迹农场』卡片进入
        logger.info("尝试通过右上角传送面板进入奇迹农场...")
        scr = bot.screenshot()
        h, w = scr.shape[:2]
        bot.tap_point(int(w * 0.966), int(h * 0.077), label="打开更多玩法传送面板")
        time.sleep(0.95)
        esc_scr = bot.screenshot()
        mf_card = bot.vision.find_one(esc_scr, "btn_goto_miracle_farm", threshold=0.75)
        if mf_card is not None:
            bot.tap_match(mf_card, wait_after=False)
            time.sleep(1.0)
            self._confirm_popup_if_yellow(bot)
            return self._wait_until_in_miracle_farm(bot, timeout_sec=10.0)

        bot.close_modals()
        return False

    def _wait_until_in_miracle_farm(self, bot: "FarmBot", timeout_sec: float = 10.0) -> bool:
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            scr = bot.screenshot()
            if bot.is_in_miracle_farm(scr):
                logger.info("已成功进入【奇迹农场】！")
                return True
            # 若刚进图被『欢迎回来』全屏礼盒遮挡了顶部菠萝币，先点一下底部『收下礼物』位置
            h, w = scr.shape[:2]
            gift_patch = scr[int(h * 0.77) : int(h * 0.84), int(w * 0.43) : int(w * 0.57)]
            if gift_patch.size > 0:
                mb, mg, mr = gift_patch.mean(axis=(0, 1))
                if mr > 200 and mg > 175 and mb < 120:
                    bot.tap_point(int(w * 0.50), int(h * 0.81), label="收下奇迹农场欢迎礼物")
            time.sleep(0.8)
        return bot.is_in_miracle_farm()

    def _confirm_popup_if_yellow(self, bot: "FarmBot") -> bool:
        scr = bot.screenshot()
        h, w = scr.shape[:2]
        roi: ROI = (int(w * 0.46), int(h * 0.50), int(w * 0.70), int(h * 0.72))
        btn = bot.vision.find_one(scr, "popup_confirm", threshold=0.74, roi=roi)
        if btn is not None and _is_yellow_button(scr, btn):
            bot.tap_match(btn, wait_after=False)
            return True
        return False

    def _clear_miracle_popups(self, bot: "FarmBot") -> None:
        """清理奇迹农场内的『欢迎回来』『成功解锁新果实（查看/跳过）』等遮罩弹窗，确保主界面仓库按钮可用。"""
        if bot.dry_run:
            return
        for _ in range(6):
            bot.close_modals(max_attempts=2)
            scr = bot.screenshot()
            if bot.is_main_hud_visible(scr):
                break
            h, w = scr.shape[:2]
            # 1. 检查『成功解锁新果实』白色『跳过 >|』按钮 (约 0.61*W, 0.485*H)
            skip_patch = scr[int(h * 0.468) : int(h * 0.505), int(w * 0.588) : int(w * 0.640)]
            if skip_patch.size > 0 and float(np.mean(np.all(skip_patch > 225, axis=2))) > 0.45:
                bot.tap_point(int(w * 0.614), int(h * 0.486), label="跳过新果实解锁动画")
                time.sleep(0.6)
                continue
            # 2. 检查『成功解锁新果实』黄色『查看』按钮 (约 0.50*W, 0.73*H)，打开图鉴后由下一轮 close_modals 关闭
            view_patch = scr[int(h * 0.71) : int(h * 0.75), int(w * 0.47) : int(w * 0.53)]
            if view_patch.size > 0:
                mb, mg, mr = view_patch.mean(axis=(0, 1))
                if mr > 195 and mg > 175 and mb < 130:
                    bot.tap_point(int(w * 0.50), int(h * 0.73), label="关闭新果实解锁页")
                    time.sleep(0.75)
                    bot.close_modals(max_attempts=2)
                    continue
            # 3. 点击安全空白处关闭任意全屏提示遮罩
            bot.tap_point(int(w * 0.50), int(h * 0.82), label="关闭奇迹农场提示遮罩")
            time.sleep(0.55)

    def _harvest_via_whirlwind_robot(self, bot: "FarmBot") -> int:
        """前往花朵底座左侧的『小旋风』机器人处按 Q 一键收获全图成熟果实。"""
        logger.info("[奇迹农场] 复位至个人花朵底座并前往左侧【小旋风机器人】尝试一键全收...")
        bot.trigger_r_reset()
        bot.move("left", 1.00)
        bot.move("up", 0.40)
        time.sleep(0.4)

        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划调用小旋风机器人一键收获全部成熟果实。")
            return 1

        scr = bot.screenshot()
        bot._trigger_q(scr)
        time.sleep(0.85)

        if self._confirm_popup_if_yellow(bot):
            logger.info("[奇迹农场] 已确认启动【小旋风】一键收获全图成熟果实！")
            time.sleep(2.2)
            self._clear_miracle_popups(bot)
            return 2

        bot.close_modals(max_attempts=2)
        return 0

    def _harvest_via_field_patrol(self, bot: "FarmBot", rows: int = 3) -> int:
        """走入奇迹农场田地按 Q 开启『自动采摘中...』并蛇形巡游收割成熟变异果实。"""
        logger.info("[奇迹农场] 步入农田开启 Q【自动采摘中...】巡游收割...")
        bot.trigger_r_reset()
        bot.move("up", 2.00)
        time.sleep(0.35)

        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划开启自动采摘巡游 %d 排奇迹地块。", rows)
            return 1

        scr = bot.screenshot()
        h, w = scr.shape[:2]
        q_roi: ROI = (int(w * 0.77), int(h * 0.70), int(w * 0.87), int(h * 0.84))
        q_harvest = bot.vision.find_one(scr, "btn_mf_harvest_q", threshold=0.40, roi=q_roi, edge=True)
        if q_harvest is not None:
            logger.info("[奇迹农场] 识别到田间采摘篮 Q (置信度 %.2f)，开启自动连续采摘！", q_harvest.score)
        bot._trigger_q(scr)
        actions = 1
        time.sleep(0.5)

        # 从左至右多排蛇形巡田，覆盖个人奇迹农场全部 12 块种植区
        bot.move("left", 1.50)
        for r in range(rows):
            if bot.should_stop:
                break
            bot.move("right" if r % 2 == 0 else "left", 3.00)
            time.sleep(0.35)
            if r < rows - 1:
                bot.move("up", 1.25)

        # 按 R 回到花朵底座自动脱离采摘区并清理可能触发的新果实图鉴解锁框
        bot.trigger_r_reset()
        time.sleep(0.5)
        self._clear_miracle_popups(bot)
        return actions

    def _sell_harvested_fruits(self, bot: "FarmBot") -> int:
        """打开奇迹农场果实仓库，执行【批量出售 -> 确保勾选全部 -> 出售】闭环。"""
        logger.info("[奇迹农场] 打开果实仓库执行【批量出售】...")
        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划打开果实仓库批量出售已收获果实。")
            return 2

        bot.trigger_r_reset()
        self._clear_miracle_popups(bot)

        scr = bot.screenshot()
        h, w = scr.shape[:2]
        top_left_roi: ROI = (0, 0, int(w * 0.12), int(h * 0.15))

        # 确保先前无残留子面板，然后点击右上角奇迹农场『仓库』按钮 (0.966*W, 0.152*H) 打开仓库
        bot.close_modals(max_attempts=3)
        for open_attempt in range(2):
            if open_attempt == 0:
                bot.tap_point(int(w * 0.966), int(h * 0.152), label="打开奇迹农场仓库")
            elif bot.driver.platform_name == "pc":
                bot.press_key("b", hold_sec=0.08, wait_after=False)
            time.sleep(1.0)
            if bot.vision.find_one(bot.screenshot(), "btn_back_esc", threshold=0.58, roi=top_left_roi, edge=True) is not None:
                break
            self._clear_miracle_popups(bot)
        actions = 1

        try:
            bag_scr = bot.screenshot()
            sell_roi: ROI = (int(w * 0.72), int(h * 0.72), int(w * 0.92), int(h * 0.90))
            batch_btn = bot.vision.find_one(bag_scr, "btn_mf_batch_sell", threshold=0.74, roi=sell_roi)
            if batch_btn is None:
                # 切换到右侧『果实』标签页 (0.972*W, 0.368*H) 后再次查找【批量出售】
                fruits_tab = bot.vision.find_one(
                    bag_scr, "tab_mf_fruits", threshold=0.72, roi=(int(w * 0.93), int(h * 0.25), w, int(h * 0.50))
                )
                if fruits_tab is not None:
                    bot.tap_match(fruits_tab, wait_after=False)
                else:
                    bot.tap_point(int(w * 0.972), int(h * 0.368), label="切换至果实分页")
                time.sleep(0.65)
                bag_scr = bot.screenshot()
                batch_btn = bot.vision.find_one(bag_scr, "btn_mf_batch_sell", threshold=0.74, roi=sell_roi)
            if batch_btn is None:
                batch_btn = bot.vision.find_one(bag_scr, "btn_batch_sell", threshold=0.74, roi=sell_roi)

            if batch_btn is None:
                logger.info("[奇迹农场] 仓库中未检测到可点击的批量出售按钮（可能当前无果实可卖）。")
                return actions

            logger.info("[奇迹农场] 点击【批量出售】(置信度 %.2f)...", batch_btn.score)
            bot.tap_match(batch_btn, wait_after=False)
            actions += 1
            time.sleep(0.85)

            # 检查『全部』复选框 (约 0.694*W, 0.775*H) 是否已呈绿色勾选状态；若未勾选则点击勾选
            mode_scr = bot.screenshot()
            cb_x, cb_y = int(w * 0.694), int(h * 0.775)
            cb_patch = mode_scr[
                max(0, cb_y - int(h * 0.016)) : min(h, cb_y + int(h * 0.016)),
                max(0, cb_x - int(w * 0.012)) : min(w, cb_x + int(w * 0.012)),
            ]
            if cb_patch.size > 0:
                mb, mg, mr = cb_patch.mean(axis=(0, 1))
                is_checked = bool(mg > 150 and mg > mr + 25)
                if not is_checked:
                    logger.info("[奇迹农场] 勾选【全部】未锁定果实...")
                    bot.tap_point(cb_x, cb_y, label="勾选全部果实")
                    actions += 1
                    time.sleep(0.45)
                    mode_scr = bot.screenshot()

            # 点击右下角亮黄色【出售】按钮 (btn_warehouse_sell_confirm)
            confirm_roi: ROI = (int(w * 0.78), int(h * 0.73), int(w * 0.96), int(h * 0.90))
            sell_confirm = bot.vision.find_one(
                mode_scr, "btn_warehouse_sell_confirm", threshold=0.74, roi=confirm_roi
            )
            if sell_confirm is not None and _is_yellow_button(mode_scr, sell_confirm):
                logger.info("[奇迹农场] 点击黄色【出售】按钮完成果实售卖！")
                bot.tap_match(sell_confirm, wait_after=False)
                actions += 1
                time.sleep(0.85)
                if self._confirm_popup_if_yellow(bot):
                    actions += 1
                    time.sleep(0.85)
            else:
                logger.info("[奇迹农场] 当前无可出售的未锁定果实。")
        finally:
            bot.close_modals(max_attempts=3)

        return actions
