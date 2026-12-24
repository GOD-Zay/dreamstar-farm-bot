"""核心模块单元测试（覆盖四大平台驱动工厂、自适应分辨率缩放、全农场 16 大任务、室内/户外识别、弹射器与安全保护机制）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np

from core.bot import FarmBot
from core.config import load_config
from core.gui import build_runtime_config, extract_selections_from_config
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

    def test_task_registry_contains_all_seventeen_tasks(self) -> None:
        expected = (
            "npc",
            "pet",
            "aquarium",
            "ranch_gift",
            "cabin",
            "restaurant",
            "cart",
            "patrol_farm",
            "ranch",
            "fishing",
            "bless",
            "miracle_farm",
            "hotspring",
            "sell",
            "harvest",
            "plant",
            "water",
        )
        for name in expected:
            self.assertIn(name, TASK_REGISTRY)
        self.assertEqual(len(TASK_REGISTRY), 17)

    def test_auto_resolution_scaling_and_yellow_button_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"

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

            yellow_img = np.zeros((100, 200, 3), dtype=np.uint8)
            yellow_img[20:70, 30:170] = (75, 215, 240)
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

    def test_new_deep_farm_tasks_dry_run_and_spot_detection(self) -> None:
        """验证新增 8 大深度玩法任务（NPC/宠物/水族箱/码头宝箱/小屋6加工器/餐厅室内/小推车/温泉喝茶）及室内识别逻辑。"""
        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"

            canvas = np.full((939, 1616, 3), 30, dtype=np.uint8)
            p_reno = make_pattern(41, size=(56, 62))
            p_aqua_e = make_pattern(42, size=(70, 70))
            p_bowl = make_pattern(43, size=(80, 80))
            p_hs = make_pattern(44, size=(90, 90))
            p_wh = make_pattern(45, size=(60, 65))
            p_mf_coin = make_pattern(46, size=(46, 46))
            # 确保 btn_warehouse 平均亮度 > 95
            p_wh[:, :] = np.clip(p_wh.astype(np.int32) + 80, 0, 255).astype(np.uint8)

            imwrite_unicode(platform_dir / "btn_indoor_reno.png", p_reno)
            imwrite_unicode(platform_dir / "btn_aquarium_collect_e.png", p_aqua_e)
            imwrite_unicode(platform_dir / "action_feed_bowl.png", p_bowl)
            imwrite_unicode(platform_dir / "action_hotspring.png", p_hs)
            imwrite_unicode(platform_dir / "btn_warehouse.png", p_wh)
            imwrite_unicode(platform_dir / "icon_mf_coin.png", p_mf_coin)

            paste(canvas, p_wh, (1525, 130))

            # 1. 验证全 8 项新增任务在 dry_run 流水线下全部零异常跑通
            vision = VisionEngine(template_dir=tpl_root, platform="mock", threshold=0.80)
            dry_driver = MockDriver(canvas)
            dry_bot = FarmBot(
                driver=dry_driver,
                vision=vision,
                config={
                    "dry_run": True,
                    "action_delay_sec": 0.01,
                    "jitter_sec": 0.0,
                    "tap_jitter_px": 0,
                    "enabled_tasks": [
                        "npc",
                        "pet",
                        "aquarium",
                        "ranch_gift",
                        "cabin",
                        "restaurant",
                        "cart",
                        "miracle_farm",
                        "hotspring",
                    ],
                },
            )
            dry_summary = dry_bot.run_once()
            for task_name, count in dry_summary.items():
                self.assertGreaterEqual(count, 0, f"任务 {task_name} 执行异常")
            self.assertFalse(dry_bot.is_indoors(canvas))
            self.assertFalse(dry_bot.is_in_miracle_farm(canvas))
            self.assertTrue(dry_bot.is_main_hud_visible(canvas))

            # 2. 验证贴上装修扳手图标后 is_indoors() 准确识别为室内，贴上菠萝币后识别为奇迹农场
            indoor_canvas = canvas.copy()
            paste(indoor_canvas, p_reno, (1468, 42))
            self.assertTrue(dry_bot.is_indoors(indoor_canvas))

            mf_canvas = canvas.copy()
            paste(mf_canvas, p_mf_coin, (922, 46))
            self.assertTrue(dry_bot.is_in_miracle_farm(mf_canvas))

            # 3. 验证水族箱原地收金币 + 宠物原地喂食 + 温泉原地坐下并按 Q 喝茶
            spot_canvas = canvas.copy()
            c_aqua = paste(spot_canvas, p_aqua_e, (1405, 632))
            c_bowl = paste(spot_canvas, p_bowl, (1415, 775))
            spot_driver = MockDriver(spot_canvas)
            spot_bot = FarmBot(
                driver=spot_driver,
                vision=vision,
                config={
                    "dry_run": False,
                    "action_delay_sec": 0.01,
                    "jitter_sec": 0.0,
                    "tap_jitter_px": 0,
                    "enabled_tasks": ["aquarium", "pet"],
                    "tasks": {
                        "aquarium": {"navigate_from_origin": False},
                        "pet": {"navigate_from_origin": False, "edge_threshold": 0.35},
                    },
                },
            )
            self.assertEqual(spot_bot.run_once(), {"aquarium": 1, "pet": 1})
            self.assertIn(c_aqua, spot_driver.taps)
            self.assertIn(c_bowl, spot_driver.taps)

            hs_canvas = canvas.copy()
            c_hs = paste(hs_canvas, p_hs, (1410, 770))
            hs_driver = MockDriver(hs_canvas)
            hs_bot = FarmBot(
                driver=hs_driver,
                vision=vision,
                config={
                    "dry_run": False,
                    "action_delay_sec": 0.01,
                    "jitter_sec": 0.0,
                    "tap_jitter_px": 0,
                    "enabled_tasks": ["hotspring"],
                    "tasks": {
                        "hotspring": {
                            "navigate_from_origin": False,
                            "soak_duration_sec": 0.01,
                            "drink_tea": True,
                            "edge_threshold": 0.35,
                        }
                    },
                },
            )
            self.assertEqual(hs_bot.run_once(), {"hotspring": 2})
            self.assertEqual(hs_driver.taps[0], c_hs)

    def test_gui_granular_task_selection_and_graceful_stop(self) -> None:
        """验证 GUI 细粒度勾选（如只勾收菜+钓鱼、只勾餐厅+小屋）配置编译及优雅停止机制。"""
        base_cfg = load_config("config.example.yaml")

        # 1. 用户只勾选「收菜」+「钓鱼」（不种菜、不浇水）
        sel_harvest_fish = {
            "do_crop_harvest": True,
            "do_crop_plant": False,
            "do_crop_water": False,
            "protect_rare_crop": True,
            "do_ranch_harvest": False,
            "do_ranch_feed": False,
            "task_pet": False,
            "task_ranch_gift": False,
            "task_fishing": True,
            "task_aquarium": False,
            "task_restaurant": False,
            "task_cabin": False,
            "task_npc": False,
            "task_bless": False,
            "task_cart": False,
            "task_hotspring": False,
            "task_sell": False,
            "platform": "pc",
            "max_catches": 20,
            "preferred_spirit": "merchant",
            "interval_sec": 150,
            "dry_run": True,
        }
        built = build_runtime_config(base_cfg, sel_harvest_fish)
        self.assertEqual(built["enabled_tasks"], ["patrol_farm", "fishing"])
        self.assertTrue(built["tasks"]["patrol_farm"]["do_harvest"])
        self.assertFalse(built["tasks"]["patrol_farm"]["do_plant"])
        self.assertFalse(built["tasks"]["patrol_farm"]["do_water"])
        self.assertEqual(built["tasks"]["patrol_farm"]["protect_templates"], ["protect_bawanghua"])
        self.assertEqual(built["tasks"]["fishing"]["max_catches"], 20)

        # 2. 反向提取复选框状态应与用户勾选完全一致
        restored = extract_selections_from_config(built)
        self.assertTrue(restored["do_crop_harvest"])
        self.assertFalse(restored["do_crop_plant"])
        self.assertFalse(restored["do_crop_water"])
        self.assertTrue(restored["task_fishing"])
        self.assertFalse(restored["task_restaurant"])

        # 2b. 验证只勾选「奇迹农场收菜」（不卖菜）精准生成 miracle_farm 任务参数
        sel_mf_only = dict(sel_harvest_fish, do_crop_harvest=False, task_fishing=False, do_mf_harvest=True, do_mf_sell=False)
        built_mf = build_runtime_config(base_cfg, sel_mf_only)
        self.assertEqual(built_mf["enabled_tasks"], ["miracle_farm"])
        self.assertTrue(built_mf["tasks"]["miracle_farm"]["do_harvest"])
        self.assertFalse(built_mf["tasks"]["miracle_farm"]["do_sell"])
        restored_mf = extract_selections_from_config(built_mf)
        self.assertTrue(restored_mf["do_mf_harvest"])
        self.assertFalse(restored_mf["do_mf_sell"])

        # 3. 验证 request_stop() 可在调度前/调度中立即优雅停止
        with tempfile.TemporaryDirectory() as tmp:
            canvas = np.full((360, 640, 3), 20, dtype=np.uint8)
            driver = MockDriver(canvas)
            vision = VisionEngine(template_dir=Path(tmp) / "templates", platform="mock")
            bot = FarmBot(driver=driver, vision=vision, config=built)
            bot.request_stop()
            self.assertTrue(bot.should_stop)
            self.assertEqual(bot.run_once(), {})


if __name__ == "__main__":
    unittest.main()
