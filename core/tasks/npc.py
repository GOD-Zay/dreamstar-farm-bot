"""全农场 5 位居民 NPC 礼物 100% 全收集任务（NpcGiftTask）。

实机深度标定三阶段闭环机制（彻底解决 5 个 NPC 礼物漏领问题）：
1. 阶段一（中心木桥与户外访客点）：
   - 在中心木桥原点及桥前信箱、西侧餐厅广场、钓鱼台扫描并领取随行伙伴/访客礼物；
2. 阶段二（温泉石阶 5 居民聚拢磁吸领礼 —— 核心实机机制）：
   - 调用桥右弹射器直飞『温泉区域』(`use_launcher("hotspring")`)，步出温泉池踏上右侧香料温泉石阶草地 (`down 0.85s -> right 1.45s -> down 0.45s`)；
   - 紧邻温泉池右侧的小镇 5 位居民 NPC（依可、辰儿、角梦梦、喵小舞等）会自动向玩家聚拢在温泉石阶与矮竹栏旁；
   - 内置【篱笆升级键防抢占诱离】：当居民贴近『依可的家』竹篱笆导致 `Q` 键被小屋升级图标 (`btn_upgrade_q`) 抢占时，
     自动向左下方退半步 (`left 0.65s -> down 0.30s`) 等待 1.0s 将居民诱离篱笆触发区，待『[...] Q』对话钮 (`btn_talk_q`) 亮起后逐一对话领完红金/紫粉礼盒！
3. 阶段三（居民小屋室内兜底巡访）：
   - 若某位居民当天留在卧室内未外出（河对岸屋顶仍悬浮 `cottage_gift_bubble` / `cottage_purple_gift_bubble`），
     绕过温泉右侧矮竹栏末端 (`down 1.10s -> right 2.05s -> up 1.40s`) 直入小镇街道，踏上门阶点击 `action_enter_door` 进屋完成室内对话领礼并安全出门！
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, List, Optional, Set, Tuple

import numpy as np

from core.vision import ROI, MatchResult
from .base import BaseFarmTask, _action_button_roi, _is_yellow_button

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)

# 从温泉右侧绕过竹篱笆进入小镇铃铛街口后，到 5 栋居民小屋门阶的标定路径
COTTAGE_PATHS_FROM_BELL_STREET: dict[int, Tuple[str, List[Tuple[str, float]]]] = {
    1: ("1号左前居民小屋(依可/辰儿的家)", [("up", 1.10), ("right", 0.35), ("up", 0.55)]),
    2: ("2号左后居民小屋", [("right", 1.15), ("up", 2.20), ("left", 0.15), ("up", 0.90)]),
    3: ("3号中后居民小屋", [("right", 1.15), ("up", 2.25), ("right", 0.95), ("up", 0.90)]),
    4: ("4号右前居民小屋(喵小舞的家)", [("right", 1.15), ("up", 1.75), ("right", 1.40)]),
    5: ("5号右后圆顶居民小屋", [("right", 1.15), ("up", 3.15), ("right", 1.50), ("up", 0.55)]),
}


class NpcGiftTask(BaseFarmTask):
    """全农场 5 位居民 NPC 礼物 100% 全收集任务。"""

    name = "npc"
    display_name = "全图5位NPC礼物全收集（户外+温泉聚拢+居民小屋进屋）"

    def run(self, bot: "FarmBot") -> int:
        navigate = bool(self.cfg.get("navigate_from_origin", True))
        max_companion = int(self.cfg.get("max_companion_talks", 5))
        patrol_spots = bool(self.cfg.get("patrol_spawn_hubs", True))
        visit_cottages = bool(self.cfg.get("visit_resident_cottages", True))

        actions = 0
        if navigate:
            bot.reset_to_origin(cancel_hold=True)

        # 1. 中心木桥原地领完身旁随行伙伴礼物
        actions += self._talk_nearby_npcs(bot, max_rounds=max_companion)
        if not navigate:
            return actions

        # 2. 温泉石阶 5 位居民聚拢磁吸收集（最快、一次可集中收齐在户外的全部 3~5 位居民礼物）
        if visit_cottages and not bot.should_stop:
            actions += self._collect_at_hotspring_village_border(bot)

        # 3. 巡检户外其余访客刷新点（桥前信箱、西侧餐厅面包铺、钓鱼台）
        if patrol_spots and not bot.should_stop:
            hubs: List[Tuple[str, List[Tuple[str, float]]]] = [
                ("桥前访客点(信箱旁)", [("up", 1.35), ("left", 0.78)]),
                ("农田中部漫游居民点", [("up", 1.45), ("left", 2.85), ("up", 2.10)]),
                ("西侧餐厅与面包铺广场", [("left", 2.55), ("up", 2.95), ("left", 2.45)]),
                ("后方钓鱼台精灵点", [("left", 2.55), ("up", 6.48), ("right", 1.85)]),
            ]
            for hub_name, steps in hubs:
                if bot.should_stop:
                    break
                logger.info("[NPC巡检] 前往户外 %s 扫描礼物气泡...", hub_name)
                bot.reset_to_origin(cancel_hold=False)
                for direction, dur in steps:
                    bot.move(direction, dur)
                time.sleep(0.30)
                actions += self._talk_nearby_npcs(bot, max_rounds=2)
                if not bot.dry_run:
                    actions += self._home_and_talk_visible_bubble(bot)

        # 4. 屋顶雷达复核：若仍有留在卧室内未外出的居民礼物气泡，直入小镇进屋兜底领齐
        if visit_cottages and not bot.should_stop:
            actions += self._collect_remaining_indoor_cottage_gifts(bot)

        # 5. 回到中心木桥终点复核一次：温泉聚拢后跟随玩家传送回桥头的第 5 位随行居民（如角梦梦）在此顺手收尾领完
        bot.reset_to_origin(cancel_hold=False)
        if not bot.dry_run and not bot.should_stop:
            time.sleep(1.20)
            actions += self._talk_nearby_npcs(bot, max_rounds=3)
            if self._find_overhead_bubble(bot, bot.screenshot()) is not None:
                actions += self._home_and_talk_visible_bubble(bot, max_chase_steps=4)
            bot.reset_to_origin(cancel_hold=False)
        return actions

    # ==================== 阶段二：温泉石阶聚拢磁吸 + 篱笆防抢占诱离 ====================
    def _collect_at_hotspring_village_border(self, bot: "FarmBot") -> int:
        if bot.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划弹射飞往温泉石阶聚拢收集 5 位居民 NPC 礼物。")
            return 1

        logger.info("[NPC聚拢] 使用弹射装置飞往【温泉区域】石阶草地，聚拢收集小镇 5 位居民礼物...")
        if not bot.use_launcher("hotspring"):
            return 0

        actions = 1
        # 先在温泉池落地处就近检查是否有正在池内泡澡的居民 NPC（如依可泡在池内带紫粉礼盒气泡）
        time.sleep(0.35)
        actions += self._talk_nearby_npcs(bot, max_rounds=3)
        pool_scr = bot.screenshot()
        pool_bubble = self._find_overhead_bubble(bot, pool_scr)
        if pool_bubble is not None and abs(pool_bubble.x - pool_scr.shape[1] * 0.5) < pool_scr.shape[1] * 0.18:
            actions += self._home_and_talk_visible_bubble(bot, max_chase_steps=2)

        # 从温泉池南口迈出池沿，站在温泉石阶与草地中央（远离右侧竹篱笆的『升级小屋 Q』抢占区）
        bot.move("down", 0.90)
        bot.move("right", 1.55)
        bot.move("down", 0.45)
        # 等待 1.8s 让附近居民 NPC 自动向玩家靠拢
        time.sleep(1.80)

        patrol_sweeps: Tuple[Tuple[str, float], ...] = (
            ("right", 0.55),
            ("left", 0.60),
            ("up", 0.55),
            ("down", 0.65),
            ("right", 0.70),
            ("left", 0.75),
        )
        for round_i in range(8):
            if bot.should_stop:
                break
            bot.close_modals(max_attempts=1)
            scr = bot.screenshot()

            # 若当前已有可对话 Q，直接连续领完身旁所有激活居民
            if self._has_talk_q(bot, scr):
                actions += self._talk_nearby_npcs(bot, max_rounds=4)
                time.sleep(0.50)
                continue

            # 若走位过靠右触发了『依可的家 升级 Q』抢占，向左退开 0.70s 把跟脚居民诱离篱笆区
            if self._is_upgrade_q_hijacked(bot, scr):
                logger.info("[NPC聚拢] 检测到竹篱笆『升级小屋 Q』抢占，向左退半步诱离居民...")
                bot.move("left", 0.72)
                bot.move("down", 0.25)
                time.sleep(0.95)
                if self._has_talk_q(bot, bot.screenshot()):
                    actions += self._talk_nearby_npcs(bot, max_rounds=4)
                continue

            # 扫描视野内是否还有红金/紫粉礼物气泡
            bubble = self._find_overhead_bubble(bot, scr)
            if bubble is not None:
                chased = self._home_and_talk_visible_bubble(bot, max_chase_steps=4, lure_from_fence=True)
                actions += chased
                if chased > 0:
                    continue

            if round_i < len(patrol_sweeps):
                d_dir, d_sec = patrol_sweeps[round_i]
                bot.move(d_dir, d_sec)
                time.sleep(0.45)
                if self._has_talk_q(bot, bot.screenshot()):
                    actions += self._talk_nearby_npcs(bot, max_rounds=3)
            else:
                break

        return actions

    # ==================== 阶段四：屋顶气泡雷达复核与进屋兜底 ====================
    def _collect_remaining_indoor_cottage_gifts(self, bot: "FarmBot") -> int:
        if bot.dry_run:
            return 0

        actions = 0
        attempted_cottages: Set[int] = set()

        for round_idx in range(1, 6):
            if bot.should_stop:
                break
            # 前往河岸全景观测位扫描 5 栋小屋屋顶是否仍有剩余红金/紫色礼物气泡
            bot.reset_to_origin(cancel_hold=False)
            bot.move("left", 2.55)
            bot.move("up", 5.95)
            bot.move("right", 3.45)
            time.sleep(0.35)

            radar_scr = bot.screenshot()
            cottage_ids = self._detect_gift_cottages_from_radar(bot, radar_scr)
            if not cottage_ids:
                logger.info("[居民小屋雷达] 复核确认：全部 5 栋居民小屋屋顶已 0 剩余礼物气泡，5 份 NPC 礼物全部收齐！")
                break

            pending = [cid for cid in cottage_ids if cid not in attempted_cottages]
            if not pending:
                pending = [cid for cid in (1, 4, 5, 3, 2) if cid not in attempted_cottages]
            if not pending:
                break

            target_id = pending[0]
            attempted_cottages.add(target_id)
            cottage_label, steps_from_bell = COTTAGE_PATHS_FROM_BELL_STREET[target_id]
            logger.info("[居民小屋兜底] 检测到仍有未领屋顶气泡，经温泉快捷通道前往 %s...", cottage_label)

            # 通过温泉弹射 -> 绕过竹篱笆南端直达小镇铃铛街口（零桥梁柱子阻挡）
            if not bot.use_launcher("hotspring"):
                break
            bot.move("down", 1.15)
            bot.move("right", 1.55)
            bot.move("down", 1.05)
            bot.move("right", 1.95)
            bot.move("up", 1.35)
            time.sleep(0.30)

            # 若该居民其实站在门外院子里，顺手在屋外直接对话领掉
            if self._has_talk_q(bot, bot.screenshot()) or self._find_overhead_bubble(bot, bot.screenshot()) is not None:
                actions += self._home_and_talk_visible_bubble(bot, max_chase_steps=4, lure_from_fence=True)

            for direction, dur in steps_from_bell:
                bot.move(direction, dur)
            time.sleep(0.35)

            if self._has_talk_q(bot, bot.screenshot()):
                actions += self._talk_nearby_npcs(bot, max_rounds=3)
                continue

            if self._enter_resident_cottage_door(bot, cottage_label):
                actions += 1
                actions += self._collect_gifts_inside_cottage(bot, cottage_label)
                bot.exit_interior_room(room_name=cottage_label)

        return actions

    def _detect_gift_cottages_from_radar(self, bot: "FarmBot", screen: np.ndarray) -> List[int]:
        """在河岸全景截图中同时扫描红金礼物气泡与紫色礼物气泡。"""
        h, w = screen.shape[:2]
        roof_roi: ROI = (int(w * 0.18), int(h * 0.03), int(w * 0.88), int(h * 0.30))
        bubbles: List[MatchResult] = []
        for tpl in ("cottage_gift_bubble", "cottage_purple_gift_bubble"):
            bubbles.extend(bot.vision.find_all(screen, tpl, threshold=0.78, max_count=6, roi=roof_roi))
        if not bubbles:
            return []

        bubbles_sorted = sorted(bubbles, key=lambda m: m.x)
        result: List[int] = []
        for b in bubbles_sorted:
            rx = float(b.x) / float(w)
            if rx < 0.45:
                cid = 1
            elif rx < 0.53:
                cid = 2
            elif rx < 0.62:
                cid = 3
            elif rx < 0.70:
                cid = 5
            else:
                cid = 4
            if cid not in result:
                logger.info("屋顶雷达命中礼物气泡 [%s] x=%d (rx=%.3f, 置信度=%.2f) -> 映射 %d 号小屋", b.template_name, b.x, rx, b.score, cid)
                result.append(cid)
        return result

    def _enter_resident_cottage_door(self, bot: "FarmBot", cottage_label: str) -> bool:
        def _confirm_leave() -> bool:
            scr_c = bot.screenshot()
            h_c, w_c = scr_c.shape[:2]
            c_roi: ROI = (int(w_c * 0.48), int(h_c * 0.52), int(w_c * 0.68), int(h_c * 0.70))
            c_btn = bot.vision.find_one(scr_c, "popup_confirm", threshold=0.75, roi=c_roi)
            if c_btn is not None and _is_yellow_button(scr_c, c_btn):
                bot.tap_match(c_btn, wait_after=False)
                return True
            return False

        search_offsets: Tuple[Tuple[Optional[str], float], ...] = (
            (None, 0.0),
            ("right", 0.35),
            ("up", 0.45),
            ("left", 0.65),
            ("down", 0.45),
            ("right", 0.80),
        )
        for direction, dur in search_offsets:
            if direction is not None:
                bot.move(direction, dur)
                time.sleep(0.30)
            scr = bot.screenshot()
            if bot.is_indoors(scr):
                return True
            door_btn = bot.vision.find_one(
                scr, "action_enter_door", threshold=0.38, roi=_action_button_roi(scr), edge=True
            )
            if door_btn is not None:
                logger.info("识别到【%s】进门按钮 (置信度 %.2f)，点击进屋领礼！", cottage_label, door_btn.score)
                bot.tap_match(door_btn, wait_after=False)
                time.sleep(0.95)
                _confirm_leave()
                time.sleep(4.8)
                bot.close_modals(max_attempts=2)
                return bot.is_indoors()
        return False

    def _collect_gifts_inside_cottage(self, bot: "FarmBot", cottage_label: str) -> int:
        actions = 0
        if bot.close_modals(max_attempts=2) > 0:
            time.sleep(0.50)

        actions += self._home_and_talk_visible_bubble(bot, max_chase_steps=6)

        indoor_patrol: Tuple[List[Tuple[str, float]], ...] = (
            [("up", 0.40), ("left", 0.75)],
            [("up", 0.95), ("left", 0.35)],
            [("up", 0.55), ("right", 0.85)],
        )
        for steps in indoor_patrol:
            if bot.should_stop:
                break
            if bot.close_modals(max_attempts=2) > 0:
                time.sleep(0.45)
            bot.trigger_r_reset()
            for direction, dur in steps:
                bot.move(direction, dur)
            time.sleep(0.35)
            if bot.close_modals(max_attempts=2) > 0:
                time.sleep(0.50)
            scr = bot.screenshot()
            if self._has_talk_q(bot, scr):
                logger.info("[%s] 室内巡位检测到居民可对话，立即领取礼物！", cottage_label)
                actions += self._talk_nearby_npcs(bot, max_rounds=2)
            elif self._find_overhead_bubble(bot, scr) is not None:
                actions += self._home_and_talk_visible_bubble(bot, max_chase_steps=5)
        return actions

    # ==================== 通用对话检测与 3D 气泡追踪 ====================
    def _classify_q_button(self, bot: "FarmBot", screen: np.ndarray) -> Optional[str]:
        h, w = screen.shape[:2]
        q_roi: ROI = (int(w * 0.76), int(h * 0.68), int(w * 0.88), int(h * 0.85))
        best = bot.vision.classify_best(
            screen,
            ["btn_talk_q", "btn_mount_cart_q", "btn_upgrade_q", "btn_cart_power_q", "btn_interact_q"],
            threshold=0.42,
            roi=q_roi,
            edge=True,
        )
        return best.template_name if best is not None else None

    def _has_talk_q(self, bot: "FarmBot", screen: np.ndarray) -> bool:
        return self._classify_q_button(bot, screen) == "btn_talk_q"

    def _is_upgrade_q_hijacked(self, bot: "FarmBot", screen: np.ndarray) -> bool:
        return self._classify_q_button(bot, screen) == "btn_upgrade_q"

    def _talk_nearby_npcs(self, bot: "FarmBot", max_rounds: int = 3) -> int:
        actions = 0
        for _ in range(max_rounds):
            scr = bot.screenshot()
            if not self._has_talk_q(bot, scr):
                break
            logger.info("检测到身旁 NPC 可对话领奖 (btn_talk_q)，发起对话！")
            bot._trigger_q(scr)
            actions += 1
            if bot.dry_run:
                break
            time.sleep(0.65)
            if bot.is_main_hud_visible(bot.screenshot()):
                break
            dlg_res = bot.advance_npc_dialogue()
            if dlg_res < 0:
                logger.info("按 Q 打开的是非对话子界面（已自动关闭），停止当前位置重复按 Q。")
                break
            actions += dlg_res
            time.sleep(0.45)
        return actions

    def _find_overhead_bubble(self, bot: "FarmBot", screen: np.ndarray) -> Optional[MatchResult]:
        """在 3D 场景中查找 NPC 头顶红金礼盒、紫礼盒、粉礼盒或三点气泡（优先返回距离画面角色最近的气泡）。"""
        h, w = screen.shape[:2]
        scene_roi: ROI = (int(w * 0.04), int(h * 0.12), int(w * 0.96), int(h * 0.85))
        matches: List[MatchResult] = []
        for tpl, th in (
            ("npc_red_gift_bubble", 0.76),
            ("npc_purple_gift_bubble", 0.76),
            ("npc_gift_bubble", 0.78),
            ("npc_dots_bubble", 0.82),
        ):
            matches.extend(bot.vision.find_all(screen, tpl, threshold=th, max_count=5, roi=scene_roi))
        if not matches:
            return None
        char_x, char_y = w * 0.50, h * 0.56
        matches.sort(key=lambda m: (m.x - char_x) ** 2 + ((m.y + h * 0.10) - char_y) ** 2)
        return matches[0]

    def _home_and_talk_visible_bubble(
        self, bot: "FarmBot", max_chase_steps: int = 5, lure_from_fence: bool = False
    ) -> int:
        actions = 0
        for _ in range(max_chase_steps):
            bot.close_modals(max_attempts=1)
            scr = bot.screenshot()
            if self._has_talk_q(bot, scr):
                return actions + self._talk_nearby_npcs(bot, max_rounds=3)

            if lure_from_fence and self._is_upgrade_q_hijacked(bot, scr):
                logger.info("靠近 NPC 时触发篱笆『升级小屋 Q』抢占，向左下退半步将 NPC 诱离篱笆...")
                bot.move("left", 0.68)
                bot.move("down", 0.25)
                time.sleep(0.90)
                if self._has_talk_q(bot, bot.screenshot()):
                    return actions + self._talk_nearby_npcs(bot, max_rounds=3)
                continue

            bubble = self._find_overhead_bubble(bot, scr)
            if bubble is None:
                break

            h, w = scr.shape[:2]
            char_x, char_y = w * 0.50, h * 0.56
            npc_foot_x = float(bubble.x)
            npc_foot_y = float(bubble.y) + h * 0.11

            dx = (npc_foot_x - char_x) / float(w)
            dy = (npc_foot_y - char_y) / float(h)
            logger.info(
                "视野内发现最近 NPC 礼物气泡 [%s] 位于 (%d, %d)，动态走位靠近 (dx=%.2f, dy=%.2f)...",
                bubble.template_name,
                bubble.x,
                bubble.y,
                dx,
                dy,
            )

            if abs(dy) > 0.045:
                dur_y = min(0.80, max(0.20, abs(dy) * 2.0))
                bot.move("down" if dy > 0 else "up", dur_y)
            if abs(dx) > 0.045:
                dur_x = min(0.85, max(0.22, abs(dx) * 2.1))
                bot.move("right" if dx > 0 else "left", dur_x)
            time.sleep(0.30)

        scr = bot.screenshot()
        if lure_from_fence and self._is_upgrade_q_hijacked(bot, scr):
            bot.move("left", 0.68)
            time.sleep(0.90)
            scr = bot.screenshot()
        if self._has_talk_q(bot, scr):
            actions += self._talk_nearby_npcs(bot, max_rounds=3)
        return actions
