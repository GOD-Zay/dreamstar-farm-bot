"""农场小屋（大西瓜屋）室内 6 台加工机器全自动收料与续投任务（CabinProcessorTask）。

实机标定完整闭环机制：
1. 进小屋：从中心木桥 R 复位 -> 沿农田西侧外道抵达大西瓜屋粉色门口 (`left 2.55s -> up 5.90s -> left 1.25s -> up 1.55s`)，
   识别右下角开门主按钮 (`action_enter_door`) 点击进入『农场小屋』室内（自动兼容户外藏品未拾取确认弹窗）；
2. 逐台确定性复位巡检全部 6 台加工器（消除链式走位累积碰撞误差）：
   - 实机标定小屋前排横向无遮挡走廊位于 `up 1.30s`（恰好穿过门口金桔盆栽且位于黄色地灯阵列前方）；
   - 每次均从室内 `R` 原点出发 -> `up 1.30s` -> 横移对应秒数 (`0.38s / 0.76s / 1.18s`) -> `down 0.28s` 正对机器触发区：
     * 左侧 3 台：`#1 左内 (left 0.38s)`、`#2 左中 (left 0.76s)`、`#3 左外贴墙 (left 1.18s)`
     * 右侧 3 台：`#4 右内 (right 0.38s)`、`#5 右中 (right 0.76s)`、`#6 右外贴墙 (right 1.18s)`
3. 单台机器完整状态机：
   - 加工完毕 (`action_harvest`) -> 点击收取成品 -> 等待状态刷新；
   - 自动预持配方 (`cancel_hold`) -> 单击主按钮一键续投；若该配方原料不足仍为空设备则取消手持并打开列表选新原料；
   - 空闲未持配方 (`action_plant_list`) -> 打开加工面板点选首个亮黄色【选择】可用配方并投料；
   - 单台处理完毕后主动清理残留手持 (`cancel_held_item`)，防止跨机器串配方；
4. 安全出门回农场：室内 R 复位 -> 向下踏上出门脚垫 (`down 1.35s`) -> 返回农场中心木桥。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, List, Tuple

from core.vision import ROI
from .base import BaseFarmTask, _action_button_roi, _has_white_info_card, _is_yellow_button

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)

# 实机标定的 6 台加工器独立复位偏移：(机器编号, 横移方向, 横移秒数)
CABIN_MACHINE_SPOTS: List[Tuple[int, str, float]] = [
    (1, "left", 0.48),
    (2, "left", 0.78),
    (3, "left", 1.18),
    (4, "right", 0.46),
    (5, "right", 0.76),
    (6, "right", 1.18),
]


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
            if not navigate:
                return self._handle_machine(bot, 1, do_harvest, do_reload, edge_th)

            corridor_up = float(self.cfg.get("corridor_up_sec", 1.30))
            face_down = max(0.38, float(self.cfg.get("face_down_sec", 0.40)))

            for machine_idx, side_dir, side_sec in CABIN_MACHINE_SPOTS:
                if bot.should_stop:
                    break
                bot.close_modals(max_attempts=2)
                bot.cancel_held_item()
                bot.trigger_r_reset()
                bot.move("up", corridor_up)
                bot.move(side_dir, side_sec)
                bot.move("down", face_down)
                time.sleep(0.28)
                actions += self._handle_machine(bot, machine_idx, do_harvest, do_reload, edge_th)
        finally:
            if navigate:
                bot.exit_interior_room(room_name="农场小屋")

        return actions

    def _navigate_and_enter_cabin(self, bot: "FarmBot") -> bool:
        """从中心木桥出发抵达大西瓜屋粉色门阶，点击开门按钮进入室内，自动兼容藏品未拾取确认弹窗。"""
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
        """处理当前面前的单台加工机器：收成品 -> 续投原料 -> 清理手持。"""
        screen = bot.screenshot()
        if not bot.dry_run and not _has_white_info_card(screen):
            # 若初次停步距离机器前沿差半步未弹白卡，自动向前微贴 0.18s 复核，确保 6 台机器 100% 识别
            bot.move("down", 0.18)
            time.sleep(0.25)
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
                time.sleep(1.15)
                screen = bot.screenshot()

        # 2. 若机器处于空设备/空闲状态，续投原料启动下一批加工
        if do_reload and not bot.dry_run:
            has_card = _has_white_info_card(screen)
            if harvested or has_card:
                reloaded = False
                # 情况 A：刚收获完后自动预持上一轮加工配方（出现 cancel_hold），单击主按钮直接续投
                if bot.vision.find_one(screen, "cancel_hold", threshold=0.72, roi=cancel_roi) is not None:
                    still_harvest = bot.vision.find_one(
                        screen, "action_harvest", threshold=edge_th + 0.05, roi=act_roi, edge=True
                    )
                    if still_harvest is None:
                        logger.info("[小屋加工器 #%d] 已预持上一轮配方，单击主按钮一键续投原料！", machine_idx)
                        bot.tap_point(int(w * 0.90), int(h * 0.87), label=f"加工器#{machine_idx}续投")
                        actions += 1
                        time.sleep(0.65)
                        bot.cancel_held_item()
                        screen = bot.screenshot()
                        # 若上一轮配方原料耗尽，取消手持后主按钮仍会显示 action_plant_list，自动走下方兜底选新原料
                        if bot.vision.find_one(screen, "action_plant_list", threshold=edge_th, roi=act_roi, edge=True) is None:
                            reloaded = True

                # 情况 B：空闲空设备（显示打开列表图标 action_plant_list），打开加工面板点选首个可用原料
                if not reloaded:
                    list_btn = bot.vision.find_one(
                        screen, "action_plant_list", threshold=edge_th, roi=act_roi, edge=True
                    )
                    if list_btn is not None:
                        logger.info("[小屋加工器 #%d] 检测到空闲加工器，打开列表选择可用原料配方...", machine_idx)
                        bot.tap_match(list_btn, wait_after=False)
                        time.sleep(0.85)
                        sel_cnt = self._select_first_processable_item(bot)
                        if sel_cnt > 0:
                            actions += sel_cnt
                            bot.tap_point(int(w * 0.90), int(h * 0.87), label=f"加工器#{machine_idx}投料")
                            actions += 1
                            time.sleep(0.60)
                    else:
                        logger.info("[小屋加工器 #%d] 当前正在加工中，无需操作。", machine_idx)
            else:
                logger.warning("[小屋加工器 #%d] 未检测到机器信息卡，尝试向前半步复核...", machine_idx)

        if not bot.dry_run:
            bot.cancel_held_item()
        return actions

    def _select_first_processable_item(self, bot: "FarmBot") -> int:
        """在加工选择面板中点选首个可加工原料并点击亮黄色【选择】按钮。"""
        scr = bot.screenshot()
        h, w = scr.shape[:2]
        confirm_roi: ROI = (int(w * 0.65), int(h * 0.72), w, int(h * 0.90))
        for ry in (0.36, 0.52, 0.66):
            for rx in (0.70, 0.79, 0.88):
                bot.tap_point(int(w * rx), int(h * ry), label="候选加工配方")
                time.sleep(0.42)
                cur = bot.screenshot()
                confirm = bot.vision.find_one(cur, "plant_confirm", threshold=0.75, roi=confirm_roi)
                if confirm is not None and _is_yellow_button(cur, confirm):
                    bot.tap_match(confirm, wait_after=False)
                    time.sleep(0.50)
                    return 2
        bot.close_modals()
        return 0
