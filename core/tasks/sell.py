"""仓库自动批量售卖任务（SellWarehouseTask）。

执行流程：
1. 点击右上角「仓库」按钮（btn_warehouse.png，PC 端也支持按 B 键）；
2. 依次切换到配置中启用的分类标签（tab_crops 作物 / tab_animals 动物 / tab_aquatic 水产 / tab_process 加工）；
3. 识别并点击底部绿色「批量售卖」按钮（btn_batch_sell.png），如有二次确认弹窗自动确认；
4. 点击左上角「Esc 返回」（btn_back_esc.png）回到农场界面。
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, List

from .base import BaseFarmTask

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)

CATEGORY_TEMPLATE_MAP = {
    "crops": "tab_crops",
    "animals": "tab_animals",
    "aquatic": "tab_aquatic",
    "process": "tab_process",
}


class SellWarehouseTask(BaseFarmTask):
    """仓库自动批量售卖任务。"""

    name = "sell"
    display_name = "仓库自动批量售卖"

    def run(self, bot: "FarmBot") -> int:
        categories: List[str] = list(self.cfg.get("categories", ["crops"]))
        confirm_sell = bool(self.cfg.get("confirm_sell", True))

        actions = 0
        screen = bot.screenshot()

        # 1. 打开仓库
        warehouse_btn = bot.vision.find_one(screen, "btn_warehouse", threshold=0.78)
        if warehouse_btn is not None:
            logger.info("点击【仓库】按钮打开仓库。")
            bot.tap_match(warehouse_btn)
            actions += 1
        elif bot.driver.platform_name == "pc":
            logger.info("尝试按快捷键 B 打开仓库。")
            bot.press_key("b")
            actions += 1
        else:
            logger.warning("未在画面中找到仓库按钮 (btn_warehouse.png)，跳过售卖任务。")
            return 0

        # 2. 按分类批量售卖
        try:
            for cat in categories:
                tab_tpl = CATEGORY_TEMPLATE_MAP.get(cat, cat)
                screen = bot.screenshot()
                tab_match = bot.vision.find_one(screen, tab_tpl, threshold=0.78)
                if tab_match is not None:
                    logger.info("切换到仓库分类: %s", cat)
                    bot.tap_match(tab_match)
                    actions += 1

                screen = bot.screenshot()
                h, w = screen.shape[:2]
                sell_btn = bot.vision.find_one(screen, "btn_batch_sell", threshold=0.76)
                if sell_btn is not None:
                    logger.info("点击【批量售卖】(%s)。", cat)
                    bot.tap_match(sell_btn)
                    actions += 1

                    if confirm_sell:
                        # 勾选左下侧『全部』未锁定物品复选框并点击黄色【出售】
                        mode_scr = bot.screenshot()
                        cb_x, cb_y = int(w * 0.686), int(h * 0.786)
                        cb_patch = mode_scr[
                            max(0, cb_y - int(h * 0.015)) : min(h, cb_y + int(h * 0.015)),
                            max(0, cb_x - int(w * 0.012)) : min(w, cb_x + int(w * 0.012)),
                        ]
                        if cb_patch.size > 0:
                            mb, mg, mr = cb_patch.mean(axis=(0, 1))
                            if not (mg > 150 and mg > mr + 25):
                                bot.tap_point(cb_x, cb_y, label="勾选全部")
                                actions += 1
                                bot.sleep(0.45)

                        screen = bot.screenshot()
                        for confirm_tpl in ("btn_warehouse_sell_confirm", "sell_confirm", "popup_confirm"):
                            found = bot.vision.find_one(screen, confirm_tpl, threshold=0.75)
                            if found is not None:
                                bot.tap_match(found)
                                actions += 1
                                break
                        screen = bot.screenshot()
                        sec_confirm = bot.vision.find_one(screen, "popup_confirm", threshold=0.75)
                        if sec_confirm is not None:
                            bot.tap_match(sec_confirm)
                            actions += 1
        finally:
            # 3. 返回农场主界面
            screen = bot.screenshot()
            back_btn = bot.vision.find_one(screen, "btn_back_esc", threshold=0.78)
            if back_btn is not None:
                logger.info("点击左上角返回按钮退出仓库。")
                bot.tap_match(back_btn)
            elif bot.driver.platform_name == "pc":
                bot.press_key("esc")

        return actions
