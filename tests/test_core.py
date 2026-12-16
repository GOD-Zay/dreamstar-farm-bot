"""核心模块单元测试（覆盖四大平台驱动工厂、自适应分辨率缩放、全农场 9 大任务与安全保护机制）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np

from core.bot import FarmBot
from core.tasks import TASK_REGISTRY
from core.tasks.patrol_farm import _is_yellow_button
from core.vision import MatchResult, VisionEngine, imwrite_unicode
from drivers import (
    AndroidADBDriver,
    AndroidEmulatorDriver,
    DeviceDriver,
    IOSWDADriver,
    WindowsPCDriver,
    create_driver,
)


def make_pattern(seed: int, size: Tuple[int, int] = (40, 40)) -> np.ndarray:
    """生成具有独特纹理和清晰边缘轮廓的合成按钮模板。"""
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
        self.moves: List[Tuple[str, float]] = []
        self.keys: List[str] = []

    def connect(self) -> None:
        return None

    def screenshot(self) -> np.ndarray:
        return self.frame.copy()

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        self.swipes.append((x1, y1, x2, y2, duration_ms))

    def move(self, direction: str, duration_sec: float = 0.45) -> None:
        self.moves.append((direction, duration_sec))

    def press_key(self, key: str, hold_sec: float = 0.08) -> None:
        self.keys.append(key)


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

    def test_task_registry_contains_all_nine_tasks(self) -> None:
        expected = (
            "patrol_farm",
            "ranch",
            "fishing",
            "bless",
            "restaurant",
            "sell",
            "harvest",
            "plant",
            "water",
        )
        for name in expected:
            self.assertIn(name, TASK_REGISTRY)

    def test_auto_resolution_scaling_and_yellow_button_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"

            # 基准高度 900 下制作的 60x60 模板，在 450 高度画面（缩放 0.5x）上应自动缩放匹配成功
            p_btn = make_pattern(31, size=(60, 60))
            imwrite_unicode(platform_dir / "btn_test.png", p_btn)

            small_canvas = np.full((450, 800, 3), 20, dtype=np.uint8)
            scaled_patch = cv2.resize(p_btn, (30, 30), interpolation=cv2.INTER_AREA)
            cx, cy = paste(small_canvas, scaled_patch, (200, 150))

            vision = VisionEngine(
                template_dir=tpl_root,
                platform="mock",
                threshold=0.80,
                reference_height=900,
            )
            match = vision.find_one(small_canvas, "btn_test")
            self.assertIsNotNone(match)
            assert match is not None
            self.assertAlmostEqual(match.x, cx, delta=2)
            self.assertAlmostEqual(match.y, cy, delta=2)

            # 黄色按钮色彩校验：亮黄应通过，灰白条应被拒绝
            yellow_img = np.zeros((100, 200, 3), dtype=np.uint8)
            yellow_img[20:70, 30:170] = (75, 215, 240)  # BGR 亮黄
            grey_img = np.full((100, 200, 3), 210, dtype=np.uint8)
            fake_match = MatchResult("plant_confirm", x=100, y=45, width=140, height=50, score=0.95)
            self.assertTrue(_is_yellow_button(yellow_img, fake_match))
            self.assertFalse(_is_yellow_button(grey_img, fake_match))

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
                max_debug_images=3,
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
            self.assertLessEqual(len(list(debug_dir.glob("*.png"))), 3)

    def test_patrol_farm_rare_crop_protection_and_ranch_feed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"

            # 1. 验证仙品保护跳过
            canvas = np.full((600, 1000, 3), 25, dtype=np.uint8)
            p_action_harvest = make_pattern(21, size=(60, 60))
            p_protect = make_pattern(23, size=(80, 30))
            p_hungry = make_pattern(24, size=(50, 24))
            p_bowl = make_pattern(25, size=(60, 60))

            imwrite_unicode(platform_dir / "action_harvest.png", p_action_harvest)
            imwrite_unicode(platform_dir / "protect_bawanghua.png", p_protect)
            imwrite_unicode(platform_dir / "card_hungry.png", p_hungry)
            imwrite_unicode(platform_dir / "action_feed_bowl.png", p_bowl)

            paste(canvas, p_action_harvest, (860, 480))
            paste(canvas, p_protect, (40, 120))

            driver = MockDriver(canvas)
            vision = VisionEngine(template_dir=tpl_root, platform="mock", threshold=0.8)
            config = {
                "dry_run": False,
                "action_delay_sec": 0.01,
                "jitter_sec": 0.0,
                "tap_jitter_px": 0,
                "enabled_tasks": ["patrol_farm"],
                "tasks": {
                    "patrol_farm": {
                        "patrol_mode": "spot",
                        "edge_threshold": 0.35,
                        "protect_templates": ["protect_bawanghua"],
                    }
                },
            }
            bot = FarmBot(driver=driver, vision=vision, config=config)
            self.assertEqual(bot.run_once(), {"patrol_farm": 0})
            self.assertEqual(driver.taps, [])

            # 2. 验证牧场原地识别饥饿动物并点击粮盆补粮
            ranch_canvas = np.full((600, 1000, 3), 25, dtype=np.uint8)
            paste(ranch_canvas, p_hungry, (40, 160))
            c_bowl = paste(ranch_canvas, p_bowl, (860, 480))
            ranch_driver = MockDriver(ranch_canvas)
            ranch_bot = FarmBot(
                driver=ranch_driver,
                vision=vision,
                config={
                    "dry_run": False,
                    "action_delay_sec": 0.01,
                    "jitter_sec": 0.0,
                    "tap_jitter_px": 0,
                    "enabled_tasks": ["ranch"],
                    "tasks": {"ranch": {"navigate_from_origin": False, "edge_threshold": 0.35}},
                },
            )
            self.assertEqual(ranch_bot.run_once(), {"ranch": 1})
            self.assertEqual(ranch_driver.taps, [c_bowl])


if __name__ == "__main__":
    unittest.main()
