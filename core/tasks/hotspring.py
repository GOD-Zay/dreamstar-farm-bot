"""农场深处牛奶温泉自动坐下泡澡涨经验任务（HotSpringTask）。

实机验证机制：
1. 优先使用中心木桥右侧的【发射器】（弹射装置）点击【温泉区域】一键飞入农场右后方深处的『牛奶温泉』（仅需 2.9s）；
   若发射器未就绪则自动沿右侧竹桥步行进入温泉池；
2. 识别右下角温泉热气交互主按钮 (`action_hotspring`) 并点击坐下泡澡（持续增长经验并获得『作物熟练度获取提升10%』增益）；
3. 默认 `stay_seated_after_task: true`：当作为任务流水线最后一环配合 `--loop` 定时循环使用时，
   任务结束不按 R 复位，让角色在整个循环等待间隔期间全程坐在温泉中持续涨经验，直到下一轮巡检开始时再由首任务自动复位！
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from core.vision import ROI
from .base import BaseFarmTask
from .patrol_farm import _action_button_roi, _is_yellow_button

if TYPE_CHECKING:
    from core.bot import FarmBot

logger = logging.getLogger(__name__)


class HotSpringTask(BaseFarmTask):
    """农场深处牛奶温泉弹射直达与坐下挂机涨经验任务。"""

    name = "hotspring"
    display_name = "牛奶温泉坐下泡澡（挂机涨经验/熟练度Buff）"

    def run(self, bot: "FarmBot") -> int:
        navigate = bool(self.cfg.get("navigate_from_origin", True))
        use_catapult = bool(self.cfg.get("use_launcher", True))
        soak_sec = float(self.cfg.get("soak_duration_sec", 10.0))
        stay_seated = bool(self.cfg.get("stay_seated_after_task", True))
        drink_tea = bool(self.cfg.get("drink_tea", True))
        edge_th = float(self.cfg.get("edge_threshold", 0.38))

        actions = 0
        if navigate:
            launched = False
            if use_catapult:
                logger.info("使用桥右【弹射装置】一键飞往农场深处【牛奶温泉】...")
                launched = bot.use_launcher("hotspring")
                if launched:
                    actions += 1

            if not launched:
                logger.info("采用步行路线前往农场深处牛奶温泉...")
                bot.reset_to_origin(cancel_hold=True)
                bot.move("up", 1.45)
                bot.move("right", 1.25)
                bot.move("up", 5.80)
                bot.move("right", 2.10)
                bot.move("up", 3.20)

            # 微移半步确保站在温泉池交互区内
            bot.move("right", 0.35)
            time.sleep(0.4)

        screen = bot.screenshot()
        h, w = screen.shape[:2]
        hs_btn = bot.vision.find_one(
            screen, "action_hotspring", threshold=edge_th, roi=_action_button_roi(screen), edge=True
        )
        if hs_btn is not None:
            logger.info("识别到牛奶温泉【坐下泡澡按钮】(置信度 %.2f)，点击坐下增长经验！", hs_btn.score)
            bot.tap_match(hs_btn, wait_after=False)
            actions += 1
        else:
            logger.info("已抵达牛奶温泉池，点击主交互按钮坐下泡温泉。")
            bot.tap_point(int(w * 0.90), int(h * 0.87), label="温泉坐下")
            actions += 1

        if not bot.dry_run:
            time.sleep(0.8)
            if drink_tea:
                logger.info("在温泉中按 Q 触发【喝茶】，激活经验/熟练度大幅提升增益！")
                bot._trigger_q(bot.screenshot())
                actions += 1
                time.sleep(0.80)
                tea_scr = bot.screenshot()
                th, tw = tea_scr.shape[:2]
                c_roi: ROI = (int(tw * 0.48), int(th * 0.52), int(tw * 0.68), int(th * 0.70))
                confirm = bot.vision.find_one(tea_scr, "popup_confirm", threshold=0.74, roi=c_roi)
                if confirm is not None and _is_yellow_button(tea_scr, confirm):
                    logger.info("检测到每日温泉喝茶增益确认框，点击【确定】领取 24%% 经验加成！")
                    bot.tap_match(confirm, wait_after=False)
                    actions += 1
                    time.sleep(0.75)
            if soak_sec > 0:
                logger.info("正在温泉中泡澡获取经验 (本阶段浸泡 %.1f 秒)...", soak_sec)
                time.sleep(soak_sec)

        if navigate and not stay_seated:
            bot.reset_to_origin(cancel_hold=False)
        elif stay_seated:
            logger.info("保持坐在牛奶温泉内挂机涨经验（下一轮巡检启动时将自动复位出发）。")

        return actions
