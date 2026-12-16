"""核心模块单元测试（不依赖真机，通过合成画面与 MockDriver 验证完整链路）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np

from core.bot import FarmBot
from core.vision import VisionEngine, imwrite_unicode
from drivers import (
    AndroidADBDriver,
    AndroidEmulatorDriver,
    DeviceDriver,
    IOSWDADriver,
    WindowsPCDriver,
    create_driver,
)


def make_pattern(seed: int, size: Tuple[int, int] = (40, 40)) -> np.ndarray:
    """生成具有独特纹理的合成按钮模板，避免纯色块导致的相关系数退化。"""
    rng = np.random.default_rng(seed)
    w, h = size
    img = rng.integers(30, 230, size=(h, w, 3), dtype=np.uint8)
    cv2.rectangle(img, (2, 2), (w - 3, h - 3), (255, 255, 255), 2)
    cv2.circle(img, (w // 2, h // 2), min(w, h) // 4, (seed * 40 % 255, 180, 60), -1)
    return img


def paste(canvas: np.ndarray, patch: np.ndarray, top_left: Tuple[int, int]) -> Tuple[int, int]:
    """将 patch 贴到 canvas 上并返回其中心坐标。"""
    x, y = top_left
    h, w = patch.shape[:2]
    canvas[y : y + h, x : x + w] = patch
    return x + w // 2, y + h // 2


class MockDriver(DeviceDriver):
    """用于单元测试的模拟设备驱动。"""

    platform_name = "mock"

    def __init__(self, frame: np.ndarray) -> None:
        self.frame = frame
        self.taps: List[Tuple[int, int]] = []
        self.swipes: List[Tuple[int, int, int, int, int]] = []

    def connect(self) -> None:
        return None

    def screenshot(self) -> np.ndarray:
        return self.frame.copy()

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        self.swipes.append((x1, y1, x2, y2, duration_ms))


class TestDreamStarFarmBot(unittest.TestCase):
    def test_create_driver_all_four_platforms(self) -> None:
        cfg = {
            "pc": {"window_title": "元梦之星"},
            "emulator": {"emulator_type": "mumu"},
            "android": {"adb_path": "adb"},
            "ios": {"wda_url": "http://127.0.0.1:8100"},
        }
        self.assertIsInstance(create_driver("pc", cfg), WindowsPCDriver)
        self.assertIsInstance(create_driver("emulator", cfg), AndroidEmulatorDriver)
        self.assertIsInstance(create_driver("android", cfg), AndroidADBDriver)
        self.assertIsInstance(create_driver("ios", cfg), IOSWDADriver)
        with self.assertRaises(ValueError):
            create_driver("unknown_os", cfg)

    def test_one_click_harvest_plant_water_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"
            debug_dir = Path(tmp) / "debug"

            canvas = np.full((360, 640, 3), 20, dtype=np.uint8)
            p_harvest = make_pattern(1)
            p_plant = make_pattern(2)
            p_seed = make_pattern(3)
            p_confirm = make_pattern(4)
            p_water = make_pattern(5)

            imwrite_unicode(platform_dir / "harvest_all.png", p_harvest)
            imwrite_unicode(platform_dir / "plant_all.png", p_plant)
            imwrite_unicode(platform_dir / "seed_target.png", p_seed)
            imwrite_unicode(platform_dir / "plant_confirm.png", p_confirm)
            imwrite_unicode(platform_dir / "water_all.png", p_water)

            c_harvest = paste(canvas, p_harvest, (40, 40))
            c_plant = paste(canvas, p_plant, (160, 40))
            c_seed = paste(canvas, p_seed, (280, 40))
            c_confirm = paste(canvas, p_confirm, (400, 40))
            c_water = paste(canvas, p_water, (520, 40))

            driver = MockDriver(canvas)
            vision = VisionEngine(
                template_dir=tpl_root,
                platform="mock",
                threshold=0.9,
                debug_dir=debug_dir,
                save_debug=True,
            )
            config = {
                "dry_run": False,
                "action_delay_sec": 0.01,
                "jitter_sec": 0.0,
                "tap_jitter_px": 0,
                "enabled_tasks": ["harvest", "plant", "water"],
                "tasks": {
                    "harvest": {"prefer_one_click": True, "dismiss_popup": False},
                    "plant": {"prefer_one_click": True, "seed_template": "seed_target"},
                    "water": {"prefer_one_click": True},
                },
            }

            bot = FarmBot(driver=driver, vision=vision, config=config)
            summary = bot.run_once()

            self.assertEqual(summary, {"harvest": 1, "plant": 3, "water": 1})
            self.assertEqual(driver.taps, [c_harvest, c_plant, c_seed, c_confirm, c_water])
            self.assertTrue(any(debug_dir.glob("*.png")))

    def test_multi_plot_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"

            canvas = np.full((360, 640, 3), 15, dtype=np.uint8)
            p_bubble = make_pattern(10)
            p_water = make_pattern(11)

            imwrite_unicode(platform_dir / "harvest_bubble.png", p_bubble)
            imwrite_unicode(platform_dir / "water_icon.png", p_water)

            paste(canvas, p_bubble, (50, 50))
            paste(canvas, p_bubble, (150, 50))
            paste(canvas, p_water, (50, 180))
            paste(canvas, p_water, (150, 180))
            paste(canvas, p_water, (250, 180))

            driver = MockDriver(canvas)
            vision = VisionEngine(template_dir=tpl_root, platform="mock", threshold=0.9)
            config = {
                "dry_run": True,
                "action_delay_sec": 0.01,
                "jitter_sec": 0.0,
                "tap_jitter_px": 0,
                "enabled_tasks": ["harvest", "water"],
                "tasks": {
                    "harvest": {"prefer_one_click": False, "dismiss_popup": False},
                    "water": {"prefer_one_click": False},
                },
            }

            bot = FarmBot(driver=driver, vision=vision, config=config)
            summary = bot.run_once()

            self.assertEqual(summary, {"harvest": 2, "water": 3})
            # dry_run 模式下不应真正调用 driver.tap
            self.assertEqual(driver.taps, [])


if __name__ == "__main__":
    unittest.main()
