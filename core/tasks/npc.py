"""全农场不固定位置 NPC 礼物与三点气泡自动寻路对话领奖任务（NpcGiftTask）。

实机验证机制：
1. 随行伙伴礼物领取：在中心木桥原点检测头顶带礼物盒 (`npc_gift_bubble`) 且激活 Q 对话气泡 (`btn_talk_q`) 的随行伙伴（依可、角梦梦、喵小舞等），循环对话直至全部领完（单次最高可领 219万+ 农场经验或作物种子）；
2. 全图不固定刷新点巡检 + 视觉气泡追踪：
   - 依次巡检农场高频 NPC 刷新锚点（桥前信箱访客点如时秒秒、西侧面包铺/餐厅前广场、后方木栈道钓鱼台精灵点）；
   - 在每个锚点扫描全屏 3D 视野内的【礼物盒气泡】(`npc_gift_bubble`) 与【`...` 三点对话气泡】(`npc_dots_bubble`)；
   - 一旦发现头顶带礼物或 `...` 标志的 NPC，自动根据气泡相对于屏幕角色中心的方向动态追踪靠近，激活 Q 键后自动点选对话选项并关闭『恭喜获得』横幅！
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, List, Optional, Tuple

import numpy as np

from core.vision import ROI, MatchResult
from .base import BaseFarmTask

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class NpcGiftTask(BaseFarmTask):
    """全农场随机位置礼物盒 / 三点气泡 NPC 自动对话领奖任务。"""

    name = "npc"
    display_name = "全图随机NPC对话领礼（礼物盒/...气泡）"

    def run(self, bot: "FarmBot") -> int:
        navigate = bool(self.cfg.get("navigate_from_origin", True))
        max_companion = int(self.cfg.get("max_companion_talks", 5))
        patrol_spots = bool(self.cfg.get("patrol_spawn_hubs", True))

        actions = 0
        if navigate:
            bot.reset_to_origin(cancel_hold=True)

        # 1. 先在中心木桥原地领完所有随行伙伴的礼物气泡
        actions += self._talk_nearby_npcs(bot, max_rounds=max_companion)

        if not navigate or not patrol_spots:
            return actions

        # 2. 巡检全图关键 NPC 刷新锚点并进行视觉气泡追踪
        hubs: List[Tuple[str, List[Tuple[str, float]]]] = [
            ("桥前访客点(时秒秒/信箱旁)", [("up", 1.35), ("left", 0.78)]),
            ("西侧面包铺与餐厅广场", [("up", 1.45), ("left", 2.65), ("up", 0.75), ("left", 1.15)]),
            ("后方钓鱼台精灵刷新点", [("left", 2.55), ("up", 6.48), ("right", 1.85)]),
        ]

        for hub_name, steps in hubs:
            logger.info("[NPC巡检] 前往 %s 扫描礼物盒与 '...' 气泡...", hub_name)
            bot.reset_to_origin(cancel_hold=False)
            for direction, dur in steps:
                bot.move(direction, dur)
            time.sleep(0.35)

            # 若刚到锚点身旁已有可对话 NPC，直接对话
            talked = self._talk_nearby_npcs(bot, max_rounds=2)
            actions += talked

            # 扫描 3D 画面中的头顶礼物气泡或 '...' 气泡并视觉追踪靠近
            if not bot.dry_run:
                actions += self._home_and_talk_visible_bubble(bot)

        bot.reset_to_origin(cancel_hold=False)
        return actions

    def _has_talk_q(self, bot: "FarmBot", screen: np.ndarray) -> bool:
        h, w = screen.shape[:2]
        q_roi: ROI = (int(w * 0.77), int(h * 0.70), int(w * 0.87), int(h * 0.84))
        best = bot.vision.classify_best(
            screen,
            ["btn_talk_q", "btn_upgrade_q", "btn_cart_power_q", "btn_interact_q"],
            threshold=0.48,
            roi=q_roi,
            edge=True,
        )
        return best is not None and best.template_name == "btn_talk_q"

    def _talk_nearby_npcs(self, bot: "FarmBot", max_rounds: int = 3) -> int:
        """若当前身旁已亮起『[...] Q』对话按钮，自动按 Q 并完成对话领奖。"""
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
                # 按 Q 未进入对话界面，避免无意义重复
                break
            dlg_res = bot.advance_npc_dialogue()
            if dlg_res < 0:
                logger.info("按 Q 打开的是非对话子界面（已自动关闭），停止当前位置重复按 Q。")
                break
            actions += dlg_res
            time.sleep(0.4)
        return actions

    def _find_overhead_bubble(self, bot: "FarmBot", screen: np.ndarray) -> Optional[MatchResult]:
        """在 3D 游戏视野内查找 NPC 头顶礼物盒气泡 (npc_gift_bubble) 或三点气泡 (npc_dots_bubble)。"""
        h, w = screen.shape[:2]
        # 排除顶部货币栏、左上角头像/信息卡与右下角技能键区域，只搜索中央 3D 场景
        scene_roi: ROI = (int(w * 0.12), int(h * 0.12), int(w * 0.84), int(h * 0.80))
        gift = bot.vision.find_one(screen, "npc_gift_bubble", threshold=0.78, roi=scene_roi)
        dots = bot.vision.find_one(screen, "npc_dots_bubble", threshold=0.80, roi=scene_roi)
        if gift is not None and dots is not None:
            return gift if gift.score >= dots.score else dots
        return gift or dots

    def _home_and_talk_visible_bubble(self, bot: "FarmBot", max_chase_steps: int = 4) -> int:
        """根据画面中识别到的头顶气泡相对角色中心的偏移，动态走位靠近 NPC 直至触发对话。"""
        actions = 0
        for _ in range(max_chase_steps):
            scr = bot.screenshot()
            if self._has_talk_q(bot, scr):
                return actions + self._talk_nearby_npcs(bot, max_rounds=2)

            bubble = self._find_overhead_bubble(bot, scr)
            if bubble is None:
                break

            h, w = scr.shape[:2]
            # 角色站立点约在屏幕 (0.50*W, 0.56*H)，NPC 脚底位置在头顶气泡下方约 0.09*H 处
            char_x, char_y = w * 0.50, h * 0.56
            npc_foot_x = float(bubble.x)
            npc_foot_y = float(bubble.y) + h * 0.09

            dx = (npc_foot_x - char_x) / float(w)
            dy = (npc_foot_y - char_y) / float(h)
            logger.info(
                "视野内发现 NPC 气泡 [%s] 位于 (%d, %d)，动态走位靠近 (dx=%.2f, dy=%.2f)...",
                bubble.template_name,
                bubble.x,
                bubble.y,
                dx,
                dy,
            )

            if abs(dx) > 0.045:
                dur_x = min(0.85, max(0.22, abs(dx) * 2.2))
                bot.move("right" if dx > 0 else "left", dur_x)
            if abs(dy) > 0.045:
                dur_y = min(0.85, max(0.22, abs(dy) * 2.2))
                bot.move("down" if dy > 0 else "up", dur_y)
            time.sleep(0.25)

        scr = bot.screenshot()
        if self._has_talk_q(bot, scr):
            actions += self._talk_nearby_npcs(bot, max_rounds=2)
        return actions
