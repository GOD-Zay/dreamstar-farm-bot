"""星宝农场自动化主控制器。

负责连接驱动、提供带人类随机抖动的点击/移动/按键辅助方法、调度已注册的农场任务，
并支持单次执行与定时循环巡检。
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
        self.action_delay_sec = float(config.get("action_delay_sec", 0.5))
        self.jitter_sec = float(config.get("jitter_sec", 0.2))
        self.tap_jitter_px = int(config.get("tap_jitter_px", 4))
        self.tasks: List[BaseFarmTask] = self._build_tasks()

    def _build_tasks(self) -> List[BaseFarmTask]:
        enabled = self.config.get("enabled_tasks", ["patrol_farm"])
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

    def sleep(self, base_sec: Optional[float] = None) -> None:
        base = self.action_delay_sec if base_sec is None else base_sec
        delay = max(0.05, base + random.uniform(0.0, self.jitter_sec))
        time.sleep(delay)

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
        """控制角色朝指定方向移动（up | down | left | right）。"""
        if self.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划移动 %s (%.2fs)", direction, duration_sec)
            return
        logger.info("角色移动 -> %s (%.2fs)", direction, duration_sec)
        self.driver.move(direction, duration_sec=duration_sec)
        if wait_after:
            self.sleep(0.25)

    def press_key(self, key: str, hold_sec: float = 0.08, wait_after: bool = True) -> None:
        """发送键盘按键。"""
        if self.dry_run:
            logger.info("[模拟运行 DRY-RUN] 计划按键 %s", key)
            return
        logger.info("发送按键 -> %s", key)
        self.driver.press_key(key, hold_sec=hold_sec)
        if wait_after:
            self.sleep(0.35)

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
        logger.info("========== 开始新一轮农场巡检（平台: %s）==========", self.driver.platform_name)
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
