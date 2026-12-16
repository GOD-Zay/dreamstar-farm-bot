"""跨平台交互式模板截图采集工具。

不同设备（PC / 安卓模拟器 / 安卓真机 / iPhone）的分辨率与 DPI 缩放各不相同，
使用本工具可直接从当前已连接设备截取游戏画面，并通过鼠标框选将按钮保存为标准模板图。

用法示例：
  python tools/capture_template.py --platform emulator --name harvest_all
  python tools/capture_template.py --platform pc --name water_icon
  python tools/capture_template.py --platform android --name seed_target
  python tools/capture_template.py --platform ios --name plant_all
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 确保从项目根目录或 tools/ 目录运行都能正确导入
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import cv2

from core.config import load_config
from core.vision import imwrite_unicode
from drivers import create_driver

RECOMMENDED_NAMES = [
    "harvest_all",
    "harvest_bubble",
    "popup_confirm",
    "popup_close",
    "plant_all",
    "empty_plot",
    "seed_target",
    "plant_confirm",
    "water_all",
    "water_icon",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="星宝农场按钮模板采集工具（支持四大平台）")
    parser.add_argument(
        "-p",
        "--platform",
        choices=["pc", "emulator", "android", "ios"],
        required=True,
        help="目标设备平台: pc | emulator | android | ios",
    )
    parser.add_argument(
        "-n",
        "--name",
        required=True,
        help=f"模板名称（不含 .png），推荐名称: {', '.join(RECOMMENDED_NAMES)}",
    )
    parser.add_argument(
        "-c",
        "--config",
        default="config.yaml",
        help="配置文件路径（默认 config.yaml）",
    )
    parser.add_argument(
        "--full-only",
        action="store_true",
        help="仅保存整张原始截图到 debug/，不弹出框选窗口（适合无桌面环境）",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    driver = create_driver(args.platform, config.get("drivers", {}) or {})

    try:
        driver.connect()
        print(f"[信息] 正在从平台 [{args.platform}] 获取游戏画面...")
        frame = driver.screenshot()
    finally:
        driver.close()

    if args.full_only:
        out = ROOT_DIR / "debug" / f"full_{args.platform}_{args.name}.png"
        imwrite_unicode(out, frame)
        print(f"[成功] 已保存原始截图到: {out}")
        return 0

    win_title = "框选目标按钮后按 Enter/Space 确认，按 C 取消"
    # 如果画面过大，按比例缩放显示以便在电脑屏幕上完整看到，再映射回原图坐标
    h, w = frame.shape[:2]
    max_display_w, max_display_h = 1280, 760
    scale = min(1.0, max_display_w / w, max_display_h / h)
    display = cv2.resize(frame, (int(w * scale), int(h * scale))) if scale < 1.0 else frame

    roi = cv2.selectROI(win_title, display, showCrosshair=True, fromCenter=False)
    cv2.destroyAllWindows()

    rx, ry, rw, rh = [int(v) for v in roi]
    if rw <= 0 or rh <= 0:
        print("[取消] 未框选有效区域，已退出。")
        return 1

    # 映射回原始截图分辨率
    ox = int(round(rx / scale))
    oy = int(round(ry / scale))
    ow = int(round(rw / scale))
    oh = int(round(rh / scale))
    crop = frame[oy : oy + oh, ox : ox + ow]

    out_path = ROOT_DIR / "templates" / args.platform / f"{args.name}.png"
    if not imwrite_unicode(out_path, crop):
        print(f"[错误] 保存模板失败: {out_path}")
        return 1

    print(f"[成功] 模板已保存到: {out_path} (尺寸: {ow}x{oh})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
