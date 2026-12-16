"""星宝农场自动化主控制器。

负责连接驱动、提供带人类随机抖动的点击/移动/按键/原点复位辅助方法、
调度已注册的全农场任务，并支持单次执行与定时循环巡检。
"""

from __future__ import annotations

import logging
import random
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
        self.tasks: List[BaseFarmTask] = self._build_tasks()

    def _build_tasks(self) -> List[BaseFarmTask]:
        enabled = self.config.get("enabled_tasks", ["patrol_farm", "ranch", "fishing", "bless"])
        tasks_cfg = self.config.get("tasks", {}) or {}
        instances: List[BaseFarmTask] = []

        for name in enabled:
            task_cls = TASK_REGISTRY.get(name)
            if task_cls is None:
                logger.warning(
                    "未知的任务名称 '%s'，已跳过（可用任务: %s）。",
                    name,
                    list(TASK_REGISTRY.keys()),
                )
                continue
            instances.append(task_cls(tasks_cfg.get(name, {}) or {}))
        return instances

    def screenshot(self) -> np.ndarray:
        return self.driver.screenshot()

    def sleep(self, base_sec: Optional[float] = None, jitter: bool = True) -> None:
        base = self.action_delay_sec if base_sec is None else base_sec
        extra = random.uniform(0.0, self.jitter_sec) if jitter else 0.0
        time.sleep(max(0.02, base + extra))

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

    def close_modals(self, max_attempts: int = 3) -> int:
        """检查画面中是否存在子界面返回按钮 (btn_back_esc) 或弹窗关闭按钮 (popup_close)，若有则自动关闭。"""
        closed = 0
        for _ in range(max_attempts):
            screen = self.screenshot()
            h, w = screen.shape[:2]
            top_left_roi: ROI = (0, 0, int(w * 0.14), int(h * 0.16))
            back = self.vision.find_one(screen, "btn_back_esc", threshold=0.72, roi=top_left_roi)
            if back is not None:
                logger.info("检测到子界面打开，点击返回按钮回农场主界面。")
                self.tap_match(back, wait_after=False)
                closed += 1
                time.sleep(0.5)
                continue

            popup_x = self.vision.find_one(screen, "popup_close", threshold=0.78)
            if popup_x is not None:
                logger.info("检测到弹窗，点击右上角关闭按钮 (popup_close)。")
                self.tap_match(popup_x, wait_after=False)
                closed += 1
                time.sleep(0.5)
                continue
            break
        return closed

    def cancel_held_item(self) -> bool:
        """若右下角手持种子/饲料/鱼饵存在蓝色取消按钮 (cancel_hold)，点击取消手持。"""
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

    def reset_to_origin(self, cancel_hold: bool = False) -> None:
        """将角色 100% 确定性复位到中心木桥原点（消除一切 3D 走位累积误差）。

        - PC 端发送 R 键复位；
        - 移动端/模拟器点击画面右下角复位按钮 (0.968*W, 0.932*H)。
        """
        if self.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划复位至中心桥原点 (R)")
            return

        self.close_modals()
        if cancel_hold:
            self.cancel_held_item()

        if self.driver.platform_name == "pc":
            self.driver.press_key("r", hold_sec=0.10)
        else:
            screen = self.screenshot()
            h, w = screen.shape[:2]
            self.driver.tap(int(w * 0.968), int(h * 0.932))
        time.sleep(0.90)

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
        """定时循环执行农场巡检，按 Ctrl+C 优雅退出。"""
        loop_cfg = self.config.get("loop", {}) or {}
        interval = int(loop_cfg.get("interval_sec", 120) if interval_sec is None else interval_sec)
        limit = int(loop_cfg.get("max_rounds", 0) if max_rounds is None else max_rounds)

        round_idx = 0
        try:
            while True:
                round_idx += 1
                logger.info("第 %d 轮巡检开始...", round_idx)
                self.run_once()
                if limit > 0 and round_idx >= limit:
                    logger.info("已达到最大巡检轮次 (%d)，正常退出。", limit)
                    break
                logger.info("等待 %d 秒后开始下一轮巡检（按 Ctrl+C 可随时停止）...", interval)
                time.sleep(interval)
        except KeyboardInterrupt:
            logger.info("收到手动中断信号，正在安全退出...")
