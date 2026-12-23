"""农场小屋（大西瓜屋）室内 6 台加工机器全自动收料与续投任务（CabinProcessorTask）。

实机验证完整闭环机制：
1. 进小屋：从中心木桥 R 复位 -> 沿农田西侧外道抵达大西瓜屋粉色门口 (`left 2.55s -> up 5.90s -> left 1.60s -> up 1.40s`)，
   识别右侧原子图标 E 按钮 (`btn_enter_cabin_e`) 点击进入『农场小屋』室内（等待约 4.4s 星形转场）；
2. 巡检全部 6 台加工器：
   - 室内按 R 复位到小屋内门口 -> 向前走 (`up 1.35s`) 越过门口金桔盆栽与地灯；
   - 向左依次访问左侧 3 台加工器（#3 -> #2 -> #1）；
   - 再次按 R 复位到小屋内门口 -> 向前走 (`up 1.35s`) -> 向右依次访问右侧 3 台加工器（#4 -> #5 -> #6）；
3. 单台机器状态机：
   - 若识别到右下角收获篮 (`action_harvest`) -> 点击收取加工成品（+150），等待 1.05s 状态刷新为『空闲/空设备』；
   - 若机器空闲且右下角已自动预持上一轮配方礼盒（存在 `cancel_hold` 蓝色取消钮）-> 直接二次点击主按钮一键续投 75 份原料！
   - 若机器为空设备且未预持配方（显示 `action_plant_list` 清单钮）-> 打开加工列表点选首个亮黄可加工配方并点击主按钮启动加工；
4. 安全出门回农场：取消手持 -> 室内 R 复位 -> 向下踏上出门脚垫 (`down 1.35s`) -> 等待转场加载回农场并复位至中心木桥。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

import numpy as np

from core.vision import ROI
from .base import BaseFarmTask
from .patrol_farm import _action_button_roi, _has_white_info_card, _is_yellow_button

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class CabinProcessorTask(BaseFarmTask):
    """农场小屋室内 6 台加工机器自动收成品与续投加工任务。"""

    name = "cabin"
    display_name = "农场小屋6台加工器（收成品/续投原料/出门）"

    def run(self, bot: "FarmBot") -> int:
        navigate = bool(self.cfg.get("navigate_from_origin", True))
        do_harvest = bool(self.cfg.get("do_harvest", True))
        do_reload = bool(self.cfg.get("do_reload", True))
        edge_th = float(self.cfg.get("edge_threshold", 0.36))

        actions = 0
        if navigate:
            if not self._navigate_and_enter_cabin(bot):
                logger.warning("未能进入农场小屋，安全复位至中心木桥。")
                bot.close_modals()
                bot.reset_to_origin(cancel_hold=False)
                return 0
            actions += 1

        try:
            # 实测小屋 6 台加工器布局：左右各 3 台（前排 2 台黑色加工器正面朝屋里 + 后排 1 台底座加工器紧贴花墙）
            # 1. 巡检左侧 3 台加工机器 (#1 前内左, #2 前外左, #3 后左花墙旁)
            bot.trigger_r_reset()
            bot.move("up", 1.55)
            # #1 前排内侧左机器（正面朝上，向下贴近正面触发）
            bot.move("left", 0.58)
            bot.move("down", 0.42)
            actions += self._handle_machine(bot, 1, do_harvest, do_reload, edge_th)
            # #2 前排外侧左机器（退回过道再向左贴花墙，向下贴近正面触发）
            bot.move("up", 0.45)
            bot.move("left", 0.72)
            bot.move("down", 0.42)
            actions += self._handle_machine(bot, 2, do_harvest, do_reload, edge_th)
            # #3 后排左侧底座加工器（从前排外侧向上走近后排机器）
            bot.move("up", 0.65)
            bot.move("right", 0.28)
            actions += self._handle_machine(bot, 3, do_harvest, do_reload, edge_th)

            # 2. 巡检右侧 3 台加工机器 (#4 前内右, #5 前外右, #6 后右花墙旁)
            bot.trigger_r_reset()
            bot.move("up", 1.55)
            # #4 前排内侧右机器
            bot.move("right", 0.58)
            bot.move("down", 0.42)
            actions += self._handle_machine(bot, 4, do_harvest, do_reload, edge_th)
            # #5 前排外侧右机器
            bot.move("up", 0.45)
            bot.move("right", 0.72)
            bot.move("down", 0.42)
            actions += self._handle_machine(bot, 5, do_harvest, do_reload, edge_th)
            # #6 后排右侧花墙底座加工器
            bot.move("up", 0.65)
            actions += self._handle_machine(bot, 6, do_harvest, do_reload, edge_th)
        finally:
            if navigate:
                bot.exit_interior_room(room_name="农场小屋")

        return actions

    def _navigate_and_enter_cabin(self, bot: "FarmBot") -> bool:
        """从中心木桥出发抵达大西瓜屋粉色门阶，识别进门按钮 (action_enter_door) 或自动转场进入室内，并兼容『藏品未拾取确定离开』弹窗。"""
        logger.info("复位至中心桥原点并前往西北侧【农场小屋】大门...")
        bot.reset_to_origin(cancel_hold=True)
        bot.move("left", 2.55)
        bot.move("up", 5.90)
        bot.move("left", 1.25)
        bot.move("up", 1.55)
        time.sleep(0.60)

        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 已抵达农场小屋门口，计划进入小屋。")
            return True

        def _confirm_leave_if_prompted() -> bool:
            scr_c = bot.screenshot()
            h_c, w_c = scr_c.shape[:2]
            c_roi: ROI = (int(w_c * 0.48), int(h_c * 0.52), int(w_c * 0.68), int(h_c * 0.70))
            c_btn = bot.vision.find_one(scr_c, "popup_confirm", threshold=0.75, roi=c_roi)
            if c_btn is not None and _is_yellow_button(scr_c, c_btn):
                logger.info("进小屋时检测到『场景内还有藏品未拾取』提示，点击【确定】进入小屋！")
                bot.tap_match(c_btn, wait_after=False)
                return True
            return False

        if _confirm_leave_if_prompted():
            time.sleep(4.8)
            return bot.is_indoors()

        if bot.is_indoors():
            logger.info("已自动踏入【农场小屋】室内！")
            return True

        # 查找右下角开门进入主按钮 (action_enter_door，切勿按 E 避免触发屋外图鉴/奖励)
        for direction, dur in ((None, 0.0), ("right", 0.35), ("up", 0.40), ("left", 0.55)):
            if direction is not None:
                bot.move(direction, dur)
                time.sleep(0.35)
            if _confirm_leave_if_prompted():
                time.sleep(4.8)
                return bot.is_indoors()
            scr = bot.screenshot()
            if bot.is_indoors(scr):
                return True
            door_btn = bot.vision.find_one(
                scr, "action_enter_door", threshold=0.38, roi=_action_button_roi(scr), edge=True
            )
            if door_btn is not None:
                logger.info("识别到农场小屋【进门按钮】(置信度 %.2f)，点击进入小屋！", door_btn.score)
                bot.tap_match(door_btn, wait_after=False)
                time.sleep(0.95)
                _confirm_leave_if_prompted()
                time.sleep(4.6)
                return bot.is_indoors()

            if not bot.is_main_hud_visible(scr):
                logger.info("检测到农场小屋转场或弹窗中，检查确认框并等待进入室内...")
                _confirm_leave_if_prompted()
                time.sleep(4.4)
                if bot.is_indoors():
                    return True

        return bot.is_indoors()

    def _handle_machine(
        self,
        bot: "FarmBot",
        machine_idx: int,
        do_harvest: bool,
        do_reload: bool,
        edge_th: float,
    ) -> int:
        """处理当前面前的单台加工机器：收成品 -> 续投原料。"""
        screen = bot.screenshot()
        h, w = screen.shape[:2]
        act_roi = _action_button_roi(screen)
        cancel_roi: ROI = (int(w * 0.85), int(h * 0.65), w, int(h * 0.88))
        actions = 0
        harvested = False

        # 1. 若加工完毕显示菜篮子 (action_harvest)，点击收获成品
        if do_harvest:
            harvest_btn = bot.vision.find_one(
                screen, "action_harvest", threshold=edge_th, roi=act_roi, edge=True
            )
            if harvest_btn is not None:
                logger.info("[小屋加工器 #%d] 识别到加工完毕 (置信度 %.2f)，点击收取成品！", machine_idx, harvest_btn.score)
                bot.tap_match(harvest_btn, wait_after=False)
                actions += 1
                harvested = True
                if bot.dry_run:
                    return actions
                time.sleep(1.05)
                screen = bot.screenshot()

        # 2. 若机器处于空设备/空闲状态，续投原料启动下一批加工
        if do_reload and not bot.dry_run:
            has_card = _has_white_info_card(screen)
            if harvested or has_card:
                # 情况 A：已自动手持上一轮加工配方（右上角出现蓝色取消钮 cancel_hold），单击主按钮即可直接投料！
                if bot.vision.find_one(screen, "cancel_hold", threshold=0.72, roi=cancel_roi) is not None:
                    # 仅当主按钮不再是收获菜篮子（确认为空闲待投料机器）时投料
                    still_harvest = bot.vision.find_one(
                        screen, "action_harvest", threshold=edge_th + 0.05, roi=act_roi, edge=True
                    )
                    if still_harvest is None:
                        logger.info("[小屋加工器 #%d] 已预持加工配方，单击主按钮一键续投原料！", machine_idx)
                        bot.tap_point(int(w * 0.90), int(h * 0.87), label=f"加工器#{machine_idx}续投")
                        actions += 1
                        time.sleep(0.55)
                else:
                    # 情况 B：未持配方且当前为空闲机器（显示打开列表图标 action_plant_list），打开列表选首个可加工项
                    list_btn = bot.vision.find_one(
                        screen, "action_plant_list", threshold=edge_th, roi=act_roi, edge=True
                    )
                    if list_btn is not None:
                        logger.info("[小屋加工器 #%d] 打开加工列表选择原料配方...", machine_idx)
                        bot.tap_match(list_btn, wait_after=False)
                        time.sleep(0.85)
                        actions += self._select_first_processable_item(bot)
                        bot.tap_point(int(w * 0.90), int(h * 0.87), label=f"加工器#{machine_idx}投料")
                        actions += 1
                        time.sleep(0.55)

        return actions

    def _select_first_processable_item(self, bot: "FarmBot") -> int:
        """在加工选择面板中点选首个可加工原料并点击黄色【选择】按钮。"""
        scr = bot.screenshot()
        h, w = scr.shape[:2]
        confirm_roi: ROI = (int(w * 0.65), int(h * 0.72), w, int(h * 0.90))
        for ry in (0.42, 0.59):
            for rx in (0.70, 0.79, 0.88):
                bot.tap_point(int(w * rx), int(h * ry), label="候选加工配方")
                time.sleep(0.45)
                cur = bot.screenshot()
                confirm = bot.vision.find_one(cur, "plant_confirm", threshold=0.75, roi=confirm_roi)
                if confirm is not None and _is_yellow_button(cur, confirm):
                    bot.tap_match(confirm, wait_after=False)
                    time.sleep(0.5)
                    return 2
        bot.close_modals()
        return 0
