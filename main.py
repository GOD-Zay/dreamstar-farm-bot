"""元梦之星 · 星宝农场跨平台自动化脚本主入口。

支持四大平台：
- pc:       Windows PC 端 / 网页云游戏
- emulator: Windows 安卓模拟器（MuMu / 雷电 / 蓝叠 / 夜神）
- android:  安卓真机（USB 调试 / 无线 ADB）
- ios:      iPhone (iOS) WebDriverAgent

常用示例：
  python main.py --platform emulator --dry-run
  python main.py --platform pc --tasks harvest plant water
  python main.py --platform android --loop --interval 120
  python main.py --platform ios --loop
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from core.bot import FarmBot
from core.config import load_config
from core.tasks import TASK_REGISTRY
from core.vision import VisionEngine
from drivers import create_driver


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="元梦之星 · 星宝农场跨平台自动化脚本（收菜 / 种菜 / 浇水）"
    )
    parser.add_argument(
        "-p",
        "--platform",
        choices=["pc", "emulator", "android", "ios"],
        default=None,
        help="覆盖配置中的运行平台: pc | emulator | android | ios",
    )
    parser.add_argument(
        "-c",
        "--config",
        default="config.yaml",
        help="配置文件路径（默认 config.yaml，不存在时自动回退 config.example.yaml）",
    )
    parser.add_argument(
        "-t",
        "--tasks",
        nargs="+",
        choices=list(TASK_REGISTRY.keys()),
        default=None,
        help="指定本次运行的任务顺序（默认读取配置文件中的 enabled_tasks）",
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help="开启定时循环巡检模式（默认仅执行一轮）",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=None,
        help="循环巡检间隔秒数（配合 --loop 使用）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="模拟运行：只截屏识别并保存标注图到 debug/，不执行实际点击",
    )
    parser.add_argument(
        "--save-debug",
        action="store_true",
        help="保存每次识别命中的调试标注图到 debug/ 目录",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="打开可视化图形操作界面（可自由勾选收菜、种菜、浇水、钓鱼等操作）",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="输出更详细的调试日志",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.gui:
        from core.gui import launch_gui

        return launch_gui(config_path=args.config)

    setup_logging(verbose=args.verbose)
    logger = logging.getLogger(__name__)

    config = load_config(args.config)
    platform = args.platform or str(config.get("platform", "emulator"))
    if args.tasks:
        config["enabled_tasks"] = args.tasks
    if args.dry_run:
        config["dry_run"] = True

    vision_cfg = config.get("vision", {}) or {}
    save_debug = bool(vision_cfg.get("save_debug", False) or args.save_debug or config.get("dry_run", False))

    template_dir = Path(vision_cfg.get("template_dir", "templates"))
    platform_tpl_dir = template_dir / platform
    if not platform_tpl_dir.exists() or not any(platform_tpl_dir.glob("*.png")):
        logger.warning(
            "目录 %s 下尚未检测到任何 .png 按钮模板！\n"
            "请先运行模板采集工具截取你的设备画面按钮：\n"
            "  python tools/capture_template.py --platform %s --name harvest_all",
            platform_tpl_dir,
            platform,
        )

    driver = create_driver(platform, config.get("drivers", {}) or {})
    try:
        driver.connect()
        ref_h = int(vision_cfg.get("reference_height", 939 if platform == "pc" else 0))
        vision = VisionEngine(
            template_dir=template_dir,
            platform=platform,
            threshold=float(vision_cfg.get("threshold", 0.80)),
            grayscale=bool(vision_cfg.get("grayscale", False)),
            min_distance_px=int(vision_cfg.get("min_distance_px", 30)),
            debug_dir=vision_cfg.get("debug_dir", "debug"),
            save_debug=save_debug,
            max_debug_images=int(vision_cfg.get("max_debug_images", 10)),
            reference_height=ref_h,
        )
        bot = FarmBot(driver=driver, vision=vision, config=config)
        if args.loop:
            bot.run_loop(interval_sec=args.interval)
        else:
            bot.run_once()
        return 0
    except Exception as exc:
        logger.error("运行失败: %s", exc)
        return 1
    finally:
        driver.close()


if __name__ == "__main__":
    sys.exit(main())
