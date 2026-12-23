"""神像每日自动祈福任务（BlessStatueTask）。

实测机制：
1. 从中心桥按 R 复位 -> 向后走下木桥 (`down 1.5s -> left 1.5s`) 到达祈福神像前；
2. 检测左上角 `今日可祈福` (card_bless_ready) 或右下角祈福主按钮 (action_bless)；
3. 点击打开三大精灵祈福界面（云精灵·伦克 / 水精灵·伊芙 / 精灵商人·星巴达），点击目标精灵并确认祈福；
4. 点击左上角返回按钮退出神像界面并复位。
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from core.vision import ROI
from .base import BaseFarmTask

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)

# 三大精灵在画面中的相对中心位置 (rx, ry)
SPIRIT_POSITIONS = {
    "cloud": (0.285, 0.56),     # 云精灵·伦克
    "water": (0.500, 0.56),     # 水精灵·伊芙（奇迹农场）
    "merchant": (0.715, 0.56),  # 精灵商人·星巴达（出售加成）
}


class BlessStatueTask(BaseFarmTask):
    """星宝农场神像每日自动祈福任务。"""

    name = "bless"
    display_name = "神像每日祈福"

    def run(self, bot: "FarmBot") -> int:
        spirit = str(self.cfg.get("preferred_spirit", "water")).lower().strip()
        navigate = bool(self.cfg.get("navigate_from_origin", True))

        if navigate:
            logger.info("复位至中心桥原点并前往神像...")
            bot.reset_to_origin(cancel_hold=True)
            bot.move("down", 1.50)
            bot.move("left", 1.50)
            bot.sleep(0.4)

        screen = bot.screenshot()
        h, w = screen.shape[:2]
        action_roi: ROI = (int(w * 0.78), int(h * 0.68), w, h)
        card_roi: ROI = (0, int(h * 0.15), int(w * 0.25), int(h * 0.48))

        bless_btn = bot.vision.find_one(
            screen, "action_bless", threshold=0.35, roi=action_roi, edge=True
        )
        bless_card = bot.vision.find_one(
            screen, "card_bless_ready", threshold=0.78, roi=card_roi
        )

        if bless_btn is None and bless_card is None:
            logger.info("当前未检测到可祈福状态（可能今日已祈福完毕）。")
            if navigate:
                bot.reset_to_origin()
            return 0

        tx = bless_btn.x if bless_btn is not None else int(w * 0.90)
        ty = bless_btn.y if bless_btn is not None else int(h * 0.87)
        logger.info("检测到神像可祈福，打开神像界面...")
        bot.tap_point(tx, ty, label="打开神像祈福")
        bot.sleep(1.1)

        # 选择目标精灵并点击底部确认按钮（如有）
        rx, ry = SPIRIT_POSITIONS.get(spirit, SPIRIT_POSITIONS["water"])
        logger.info("选择祈福精灵: %s", spirit)
        bot.tap_point(int(w * rx), int(h * ry), label=f"祈福精灵({spirit})")
        bot.sleep(0.8)

        # 检查是否弹出确认祈福按钮（通常位于画面下方中偏右或正中）
        after = bot.screenshot()
        for confirm_tpl in ("popup_confirm", "plant_confirm"):
            found = bot.vision.find_one(after, confirm_tpl, threshold=0.75)
            if found is not None:
                bot.tap_match(found)
                break

        bot.clear_ui_and_rewards(max_attempts=4)
        if navigate:
            bot.reset_to_origin()
        return 2
