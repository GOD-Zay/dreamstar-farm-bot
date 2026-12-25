"""星宝农场自动化主控制器。

负责连接驱动、提供带人类随机抖动的点击/移动/按键/原点复位辅助方法、
弹射器快速机动、NPC 对话与奖励遮罩清理、室内场景安全出门，
并调度已注册的全农场任务（支持单次执行与定时循环巡检 + 温泉挂机）。
"""

from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any, Dict, List, Optional

import numpy as np

from core.tasks import TASK_REGISTRY, BaseFarmTask
from core.vision import ROI, MatchResult, VisionEngine
from drivers.base import DeviceDriver

logger = logging.getLogger(__name__)


class FarmBot:
    """元梦之星 · 星宝农场自动化控制器。"""

    def __init__(
        self,
        driver: DeviceDriver,
        vision: VisionEngine,
        config: Dict[str, Any],
    ) -> None:
        self.driver = driver
        self.vision = vision
        self.config = config
        self.dry_run = bool(config.get("dry_run", False))
        self.action_delay_sec = float(config.get("action_delay_sec", 0.45))
        self.jitter_sec = float(config.get("jitter_sec", 0.15))
        self.tap_jitter_px = int(config.get("tap_jitter_px", 3))
        self._stop_event = threading.Event()
        self.tasks: List[BaseFarmTask] = self._build_tasks()

    @property
    def should_stop(self) -> bool:
        """指示外部（如 GUI 停止按钮）是否已请求中止当前运行。"""
        return self._stop_event.is_set()

    def request_stop(self) -> None:
        """请求优雅中止当前正在执行的任务或循环。"""
        logger.info("收到停止指令，将在当前动作结束后立即安全停止...")
        self._stop_event.set()

    def clear_stop(self) -> None:
        """重置停止标志位。"""
        self._stop_event.clear()

    def _build_tasks(self) -> List[BaseFarmTask]:
        enabled = self.config.get(
            "enabled_tasks",
            [
                "npc",
                "pet",
                "aquarium",
                "ranch_gift",
                "cabin",
                "restaurant",
                "cart",
                "fishing",
                "bless",
                "miracle_farm",
                "hotspring",
            ],
        )
        tasks_cfg = self.config.get("tasks", {}) or {}
        instances: List[BaseFarmTask] = []
        legacy_cart_aliases = {"patrol_farm", "ranch", "harvest", "plant", "water"}
        seen_names = set()

        for name in enabled:
            resolved = "cart" if name in legacy_cart_aliases else name
            if resolved != name:
                logger.info("旧版徒步任务 '%s' 已统一升级为农耕小推车任务 'cart'。", name)
            if resolved in seen_names:
                continue
            task_cls = TASK_REGISTRY.get(resolved)
            if task_cls is None:
                logger.warning(
                    "未知的任务名称 '%s'，已跳过（可用任务: %s）。",
                    name,
                    list(TASK_REGISTRY.keys()),
                )
                continue
            seen_names.add(resolved)
            instances.append(task_cls(tasks_cfg.get(resolved, {}) or {}))
        return instances

    def screenshot(self) -> np.ndarray:
        return self.driver.screenshot()

    def sleep(self, base_sec: Optional[float] = None, jitter: bool = True) -> None:
        base = self.action_delay_sec if base_sec is None else base_sec
        extra = random.uniform(0.0, self.jitter_sec) if jitter else 0.0
        self._stop_event.wait(timeout=max(0.02, base + extra))

    def tap_point(self, x: int, y: int, label: str = "") -> None:
        """执行带微小随机偏移的点击；dry_run 模式下仅记录日志不真正点击。"""
        dx = random.randint(-self.tap_jitter_px, self.tap_jitter_px) if self.tap_jitter_px > 0 else 0
        dy = random.randint(-self.tap_jitter_px, self.tap_jitter_px) if self.tap_jitter_px > 0 else 0
        tx, ty = max(0, x + dx), max(0, y + dy)

        if self.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划点击 %s -> (%d, %d)", label or "目标", tx, ty)
            return

        logger.info("点击 %s -> (%d, %d)", label or "目标", tx, ty)
        self.driver.tap(tx, ty)

    def tap_match(self, match: MatchResult, wait_after: bool = True) -> None:
        self.tap_point(match.x, match.y, label=f"{match.template_name} (置信度 {match.score:.2f})")
        if wait_after:
            self.sleep()

    def move(self, direction: str, duration_sec: float = 0.45, wait_after: bool = True) -> None:
        """控制角色朝指定方向移动（up | down | left | right 或 w | s | a | d）。"""
        if duration_sec <= 0:
            return
        if self.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划移动 %s (%.2fs)", direction, duration_sec)
            return
        logger.debug("角色移动 -> %s (%.2fs)", direction, duration_sec)
        self.driver.move(direction, duration_sec=duration_sec)
        if wait_after:
            time.sleep(0.18)

    def press_key(self, key: str, hold_sec: float = 0.08, wait_after: bool = True) -> None:
        """发送键盘按键。"""
        if self.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划按键 %s", key)
            return
        logger.info("发送按键 -> %s", key)
        self.driver.press_key(key, hold_sec=hold_sec)
        if wait_after:
            time.sleep(0.35)

    def is_main_hud_visible(self, screen: Optional[np.ndarray] = None) -> bool:
        """判断当前是否处于无暗色遮罩的正常主界面（兼容星宝农场户外、小屋、餐厅与奇迹农场，并防止『恭喜获得』半透明遮罩误判）。"""
        img = screen if screen is not None else self.screenshot()
        h, w = img.shape[:2]

        # 奇迹农场主界面校验：顶部存在高亮菠萝币且左上角无 Esc 子面板返回钮
        coin_roi: ROI = (int(w * 0.54), 0, int(w * 0.65), int(h * 0.13))
        mf_coin = self.vision.find_one(img, "icon_mf_coin", threshold=0.76, roi=coin_roi)
        if mf_coin is not None:
            top_left_roi: ROI = (0, 0, int(w * 0.11), int(h * 0.15))
            if self.vision.find_one(img, "btn_back_esc", threshold=0.60, roi=top_left_roi, edge=True) is not None:
                return False
            cx1, cy1, cx2, cy2 = mf_coin.box
            cpatch = img[max(0, cy1) : min(h, cy2), max(0, cx1) : min(w, cx2)]
            return cpatch.size > 0 and float(cpatch.mean()) > 95.0

        wh_roi: ROI = (int(w * 0.92), int(h * 0.12), w, int(h * 0.25))
        match = self.vision.find_one(img, "btn_warehouse", threshold=0.65, roi=wh_roi, edge=True)
        if match is None:
            return False
        x1, y1, x2, y2 = match.box
        patch = img[max(0, y1) : min(h, y2), max(0, x1) : min(w, x2)]
        if patch.size == 0:
            return False
        return float(patch.mean()) > 95.0

    def is_indoors(self, screen: Optional[np.ndarray] = None) -> bool:
        """检测角色当前是否处于农场小屋、星宝餐厅或居民 NPC 小屋室内。

        1. 农场小屋与餐厅室内右上角显示青蓝色扳手『装修』(btn_indoor_reno)；
        2. 5 栋居民 NPC 小屋室内隐藏了装修按钮，但房间外围左下角区域为纯黑背景且主界面仓库按钮可见。
        """
        img = screen if screen is not None else self.screenshot()
        h, w = img.shape[:2]
        reno_roi: ROI = (int(w * 0.87), int(h * 0.02), int(w * 0.97), int(h * 0.15))
        if self.vision.find_one(img, "btn_indoor_reno", threshold=0.65, roi=reno_roi, edge=True) is not None:
            return True

        # 居民小屋室内检测：左下侧外围为纯黑虚空背景，且主界面右上角仓库图标正常显示（排除黑屏转场加载页）
        void_patch = img[int(h * 0.70) : int(h * 0.86), int(w * 0.01) : int(w * 0.15)]
        if void_patch.size > 0 and float(np.mean(np.all(void_patch < 14, axis=2))) > 0.88:
            wh_roi: ROI = (int(w * 0.92), int(h * 0.12), w, int(h * 0.25))
            if self.vision.find_one(img, "btn_warehouse", threshold=0.65, roi=wh_roi, edge=True) is not None:
                return True
        return False

    def is_in_miracle_farm(self, screen: Optional[np.ndarray] = None) -> bool:
        """检测角色当前是否处于【奇迹农场】子世界（顶部货币栏显示菠萝金币图标 icon_mf_coin）。"""
        img = screen if screen is not None else self.screenshot()
        h, w = img.shape[:2]
        coin_roi: ROI = (int(w * 0.54), 0, int(w * 0.65), int(h * 0.13))
        return self.vision.find_one(img, "icon_mf_coin", threshold=0.76, roi=coin_roi) is not None

    def exit_miracle_farm(self) -> None:
        """从奇迹农场通过右上角『Esc 更多玩法 -> 星宝农场』安全传送回星宝农场中心木桥。"""
        if self.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划从奇迹农场传送返回星宝农场")
            return

        logger.info("正在从【奇迹农场】通过传送面板返回【星宝农场】...")
        self.close_modals(max_attempts=3)
        scr = self.screenshot()
        if not self.is_in_miracle_farm(scr):
            self.reset_to_origin(cancel_hold=False)
            return

        h, w = scr.shape[:2]
        self.tap_point(int(w * 0.966), int(h * 0.077), label="打开更多玩法传送面板")
        time.sleep(0.95)

        panel_scr = self.screenshot()
        star_card = self.vision.find_one(panel_scr, "btn_goto_star_farm", threshold=0.72)
        if star_card is not None:
            self.tap_match(star_card, wait_after=False)
        else:
            self.tap_point(int(w * 0.900), int(h * 0.580), label="传送回星宝农场")

        time.sleep(1.0)
        check_scr = self.screenshot()
        confirm = self.vision.find_one(check_scr, "popup_confirm", threshold=0.75)
        if confirm is not None:
            self.tap_match(confirm, wait_after=False)

        time.sleep(7.6)
        self.clear_ui_and_rewards(max_attempts=4)
        self.trigger_r_reset()

    def close_modals(self, max_attempts: int = 4) -> int:
        """检查画面中是否存在子界面返回按钮 (btn_back_esc) 或弹窗关闭按钮 (popup_close)，若有则自动关闭。"""
        closed = 0
        for _ in range(max_attempts):
            screen = self.screenshot()
            h, w = screen.shape[:2]
            top_left_roi: ROI = (0, 0, int(w * 0.11), int(h * 0.15))
            back = self.vision.find_one(
                screen, "btn_back_esc", threshold=0.60, roi=top_left_roi, edge=True
            )
            if back is not None:
                logger.info("检测到子界面打开，点击返回按钮回主界面。")
                self.tap_match(back, wait_after=False)
                closed += 1
                time.sleep(0.55)
                continue

            popup_x = self.vision.find_one(screen, "popup_close", threshold=0.78)
            if popup_x is not None:
                logger.info("检测到弹窗，点击右上角关闭按钮 (popup_close)。")
                self.tap_match(popup_x, wait_after=False)
                closed += 1
                time.sleep(0.55)
                continue

            # 若画面中央存在无右上角 X 的标准确认框（如『当前场景内还有藏品未拾取，确定要离开吗？』），在清理态点击左侧绿色【取消】恢复主界面
            confirm_roi: ROI = (int(w * 0.48), int(h * 0.52), int(w * 0.68), int(h * 0.70))
            confirm_btn = self.vision.find_one(screen, "popup_confirm", threshold=0.78, roi=confirm_roi)
            if confirm_btn is not None:
                logger.info("检测到残留确认对话框，点击【取消】恢复主界面。")
                self.tap_point(int(w * 0.42), confirm_btn.y, label="弹窗取消")
                closed += 1
                time.sleep(0.55)
                continue
            break
        return closed

    def clear_ui_and_rewards(self, max_attempts: int = 6) -> int:
        """清理一切残留弹窗、子界面返回钮以及『恭喜获得（点击空白区域关闭）』暗色横幅遮罩。"""
        if self.dry_run:
            return 0
        cleared = self.close_modals(max_attempts=3)
        for _ in range(max_attempts):
            screen = self.screenshot()
            if self.is_main_hud_visible(screen):
                break
            if self.close_modals(max_attempts=1) > 0:
                cleared += 1
                continue
            h, w = screen.shape[:2]
            # 点击中下部安全空白处 (0.50*W, 0.82*H)，远离底部 0.89*H..0.97*H 的好友/邮箱/背包按钮栏
            self.tap_point(int(w * 0.50), int(h * 0.82), label="关闭奖励遮罩/空白处")
            cleared += 1
            time.sleep(0.45)
        return cleared

    def advance_npc_dialogue(self, max_steps: int = 22) -> int:
        """在触发 NPC 对话 (Q) 后，自动点选白色对话选项气泡、推进 >> 台词并关闭延迟弹出的『恭喜获得』奖励页。"""
        if self.dry_run:
            return 1
        clicks = 0
        for _ in range(max_steps):
            screen = self.screenshot()
            if self.is_main_hud_visible(screen):
                # 二次确认：对话结束约 0.35s 后服务端才会弹出『恭喜获得』暗色横幅，等待 0.65s 复核防止遗漏
                time.sleep(0.65)
                if self.is_main_hud_visible(self.screenshot()):
                    break
                screen = self.screenshot()

            if self.close_modals(max_attempts=1) > 0:
                # 若刚按 Q 就打开了商店/图鉴等带 Esc 返回钮的子界面而非 NPC 对话，关闭后返回 -1 通知调用方停止重复按 Q
                if clicks == 0:
                    return -1
                clicks += 1
                continue

            h, w = screen.shape[:2]
            # 仅当底部存在白色 NPC 台词底框时才检测右侧白色圆角对话选项条（防止把牧场亮白地面误认为选项气泡）
            dlg_box = screen[int(h * 0.81) : int(h * 0.89), int(w * 0.32) : int(w * 0.62)]
            has_white_dlg_box = dlg_box.size > 0 and float(np.mean(np.all(dlg_box > 215, axis=2))) > 0.45

            clicked_choice = False
            if has_white_dlg_box:
                for ry in (0.777, 0.718, 0.660):
                    cy = int(h * ry)
                    y1, y2 = max(0, cy - int(h * 0.022)), min(h, cy + int(h * 0.022))
                    x1, x2 = int(w * 0.628), int(w * 0.735)
                    pill = screen[y1:y2, x1:x2]
                    if pill.size > 0 and float(np.mean(np.all(pill > 220, axis=2))) > 0.35:
                        self.tap_point(int(w * 0.680), cy, label="NPC对话选项")
                        clicks += 1
                        clicked_choice = True
                        time.sleep(0.48)
                        break

            if not clicked_choice:
                self.tap_point(int(w * 0.50), int(h * 0.82), label="推进对话/领取奖励")
                clicks += 1
                time.sleep(0.48)
        return clicks

    def cancel_held_item(self) -> bool:
        """若右下角手持种子/饲料/鱼饵/加工盒存在蓝色取消按钮 (cancel_hold)，点击取消手持。"""
        screen = self.screenshot()
        h, w = screen.shape[:2]
        roi: ROI = (int(w * 0.85), int(h * 0.65), w, int(h * 0.88))
        cancel = self.vision.find_one(screen, "cancel_hold", threshold=0.75, roi=roi)
        if cancel is not None:
            logger.info("取消当前手持物品。")
            self.tap_match(cancel, wait_after=False)
            time.sleep(0.3)
            return True
        return False

    def trigger_r_reset(self) -> None:
        """触发单次 R 复位（户外回中心木桥原点；室内回该房间内部门口原点），等待复位落地完全稳定。"""
        if self.dry_run:
            return
        if self.driver.platform_name == "pc":
            self.driver.press_key("r", hold_sec=0.10)
        else:
            screen = self.screenshot()
            h, w = screen.shape[:2]
            self.driver.tap(int(w * 0.968), int(h * 0.932))
        time.sleep(1.15)

    def reset_to_origin(self, cancel_hold: bool = False) -> None:
        """将角色 100% 确定性复位到户外中心木桥原点（若当前在小屋/餐厅室内则自动先走出大门）。"""
        if self.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划复位至中心桥原点 (R)")
            return

        self.clear_ui_and_rewards(max_attempts=4)
        cur_scr = self.screenshot()
        if self.is_in_miracle_farm(cur_scr):
            logger.info("检测到角色当前处于奇迹农场，自动传送返回星宝农场...")
            self.exit_miracle_farm()
            if cancel_hold:
                self.cancel_held_item()
            return
        if self.is_indoors(cur_scr):
            logger.info("检测到角色当前处于室内场景，自动走出大门返回农场...")
            self.exit_interior_room(room_name="室内场景")
            if cancel_hold:
                self.cancel_held_item()
            return

        if cancel_hold:
            self.cancel_held_item()

        self.trigger_r_reset()

    def exit_interior_room(self, room_name: str = "室内") -> None:
        """从农场小屋或星宝餐厅室内安全退出回到农场中心木桥。

        实测机制：室内按 R 会复位到该房间内部门口，随后向下走 (down 1.35s) 踏上出门脚垫即可触发星形转场；
        若餐厅内有顾客掉落藏品未拾取会弹出『确定要离开吗？』(popup_confirm)，自动确认后等待约 4.8s 加载回农场。
        """
        if self.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划从%s出门返回农场", room_name)
            return

        logger.info("正在从【%s】门口离开返回星宝农场...", room_name)
        self.close_modals()
        self.cancel_held_item()
        self.trigger_r_reset()
        self.move("down", 1.35, wait_after=False)
        time.sleep(0.95)

        # 检查是否弹出“当前场景内还有藏品未拾取，确定要离开吗？”确认框
        check_scr = self.screenshot()
        confirm = self.vision.find_one(check_scr, "popup_confirm", threshold=0.76)
        if confirm is not None:
            logger.info("检测到离开确认弹窗，点击【确定】离开%s。", room_name)
            self.tap_match(confirm, wait_after=False)

        time.sleep(4.8)
        self.clear_ui_and_rewards(max_attempts=3)
        self.trigger_r_reset()

    def use_launcher(self, target: str) -> bool:
        """使用中心木桥右侧的【发射器】（弹射装置）一键弹射飞往目标区域。

        :param target: 'dock'（码头区域）或 'hotspring'（温泉区域）
        :return: 是否成功通过发射器起飞
        """
        tpl_map = {
            "dock": "btn_launch_dock",
            "hotspring": "btn_launch_hotspring",
        }
        target_tpl = tpl_map.get(target)
        if target_tpl is None:
            raise ValueError(f"未知的发射器目标: {target}")

        if self.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划使用桥右弹射装置飞往: %s", target)
            return True

        for attempt in range(3):
            self.reset_to_origin(cancel_hold=(attempt == 0))
            self.move("right", 0.70)
            time.sleep(0.30)

            scr = self.screenshot()
            h, w = scr.shape[:2]
            q_roi: ROI = (int(w * 0.77), int(h * 0.70), int(w * 0.87), int(h * 0.84))
            best_q = self.vision.classify_best(
                scr,
                ["btn_talk_q", "btn_upgrade_q", "btn_cart_power_q", "btn_interact_q"],
                threshold=0.48,
                roi=q_roi,
                edge=True,
            )
            if best_q is not None and best_q.template_name == "btn_talk_q":
                logger.info("发射器旁检测到随行 NPC 对话按键抢占 Q，先完成对话领奖...")
                self._trigger_q(scr)
                time.sleep(0.65)
                self.advance_npc_dialogue()
                continue

            self._trigger_q(scr)
            time.sleep(0.85)

            launcher_scr = self.screenshot()
            top_right_roi: ROI = (int(w * 0.78), int(h * 0.05), w, int(h * 0.32))
            btn = self.vision.find_one(launcher_scr, target_tpl, threshold=0.75, roi=top_right_roi)
            if btn is not None:
                logger.info("弹射器已就绪，点击飞往【%s】！", "码头区域" if target == "dock" else "温泉区域")
                self.tap_match(btn, wait_after=False)
                time.sleep(2.95)
                return True

            back = self.vision.find_one(
                launcher_scr, "btn_back_esc", threshold=0.72, roi=(0, 0, int(w * 0.16), int(h * 0.16))
            )
            if back is not None:
                ry = 0.133 if target == "dock" else 0.206
                logger.info("弹射器界面已打开，点击相对坐标飞往【%s】。", target)
                self.tap_point(int(w * 0.893), int(h * ry), label=f"弹射-{target}")
                time.sleep(2.95)
                return True

            # 若按 Q 后误入随行伙伴对话（无返回钮且主界面消失），顺手推进完对话后重试一次
            if not self.is_main_hud_visible(launcher_scr):
                logger.info("发射器按 Q 触发了随行伙伴对话，自动领完奖励后重试打开弹射器...")
                self.advance_npc_dialogue()
                continue

        logger.warning("未能打开桥右发射器界面，将由任务执行步行回退路线。")
        self.close_modals()
        return False

    def _trigger_q(self, screen: np.ndarray) -> None:
        if self.driver.platform_name == "pc":
            self.press_key("q", hold_sec=0.08, wait_after=False)
        else:
            h, w = screen.shape[:2]
            self.tap_point(int(w * 0.818), int(h * 0.772), label="Q交互按钮")

    def trigger_e(self, screen: Optional[np.ndarray] = None) -> None:
        """触发 E 键交互（PC 按 E 或点击画面右侧 E 圆钮；移动端点击 E 圆钮位置）。"""
        img = screen if screen is not None else self.screenshot()
        h, w = img.shape[:2]
        self.tap_point(int(w * 0.890), int(h * 0.710), label="E交互按钮")

    def find_and_tap(
        self,
        template_name: str,
        screenshot: Optional[np.ndarray] = None,
        threshold: Optional[float] = None,
        roi: Optional[ROI] = None,
        wait_after: bool = True,
    ) -> Optional[MatchResult]:
        """截屏（或复用已有截图）查找模板并点击，命中则返回 MatchResult。"""
        img = screenshot if screenshot is not None else self.screenshot()
        match = self.vision.find_one(img, template_name, threshold=threshold, roi=roi)
        if match is None:
            return None
        self.tap_match(match, wait_after=wait_after)
        return match

    def run_once(self) -> Dict[str, int]:
        """按顺序执行一轮所有已启用的农场任务，返回各任务触发的操作计数。"""
        summary: Dict[str, int] = {}
        logger.info("========== 开始新一轮农场全自动巡检（平台: %s）==========", self.driver.platform_name)
        for task in self.tasks:
            if self.should_stop:
                logger.info("检测到停止信号，已中止后续任务调度。")
                break
            logger.info("--- 执行任务: %s (%s) ---", task.display_name, task.name)
            try:
                actions = task.run(self)
                summary[task.name] = actions
                logger.info("任务 [%s] 完成，本轮执行操作数: %d", task.display_name, actions)
            except Exception as exc:
                logger.exception("任务 [%s] 执行出错: %s", task.display_name, exc)
                summary[task.name] = -1
        logger.info("========== 本轮农场巡检结束，统计: %s ==========", summary)
        return summary

    def run_loop(self, interval_sec: Optional[int] = None, max_rounds: Optional[int] = None) -> None:
        """定时循环执行农场巡检（若末尾启用了 hotspring 任务，等待期间角色将全程坐在温泉内持续涨经验），按 Ctrl+C 或点击 GUI 停止可优雅退出。"""
        loop_cfg = self.config.get("loop", {}) or {}
        interval = int(loop_cfg.get("interval_sec", 180) if interval_sec is None else interval_sec)
        limit = int(loop_cfg.get("max_rounds", 0) if max_rounds is None else max_rounds)

        round_idx = 0
        try:
            while not self.should_stop:
                round_idx += 1
                logger.info("第 %d 轮巡检开始...", round_idx)
                self.run_once()
                if self.should_stop:
                    logger.info("循环巡检已按指令安全停止。")
                    break
                if limit > 0 and round_idx >= limit:
                    logger.info("已达到最大巡检轮次 (%d)，正常退出。", limit)
                    break
                logger.info("等待 %d 秒后开始下一轮巡检（若在温泉中将持续泡澡涨经验，可随时停止）...", interval)
                if self._stop_event.wait(timeout=max(1, interval)):
                    logger.info("等待期间收到停止指令，已退出循环巡检。")
                    break
        except KeyboardInterrupt:
            logger.info("收到手动中断信号，正在安全退出...")
