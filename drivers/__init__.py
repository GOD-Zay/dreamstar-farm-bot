"""驱动工厂模块。"""

from __future__ import annotations

from typing import Any, Dict

from .android_adb import AndroidADBDriver
from .android_emulator import AndroidEmulatorDriver
from .base import DeviceDriver
from .ios_wda import IOSWDADriver
from .windows_pc import WindowsPCDriver


def create_driver(platform: str, drivers_cfg: Dict[str, Any]) -> DeviceDriver:
    """根据平台标识创建对应的设备驱动实例。

    支持平台:
    - pc: Windows PC 端 / 网页云游戏
    - emulator: Windows 安卓模拟器（MuMu / 雷电 / 蓝叠 / 夜神）
    - android: 安卓真机（USB / 无线 ADB）
    - ios: iPhone (iOS) WebDriverAgent
    """
    key = platform.lower().strip()
    cfg = drivers_cfg.get(key, {}) or {}

    if key == "pc":
        return WindowsPCDriver(
            window_title=cfg.get("window_title", "元梦之星"),
            monitor_index=int(cfg.get("monitor_index", 1)),
            background_mode=bool(cfg.get("background_mode", True)),
        )
    if key == "emulator":
        return AndroidEmulatorDriver(
            adb_path=cfg.get("adb_path", "adb"),
            emulator_type=cfg.get("emulator_type", "auto"),
            serial=cfg.get("serial", ""),
        )
    if key == "android":
        return AndroidADBDriver(
            adb_path=cfg.get("adb_path", "adb"),
            serial=cfg.get("serial", ""),
        )
    if key == "ios":
        return IOSWDADriver(
            wda_url=cfg.get("wda_url", "http://127.0.0.1:8100"),
            timeout_sec=int(cfg.get("timeout_sec", 10)),
            scale_mode=str(cfg.get("scale_mode", "auto")),
        )

    raise ValueError(
        f"不支持的平台 '{platform}'，请使用: pc | emulator | android | ios"
    )


__all__ = [
    "DeviceDriver",
    "WindowsPCDriver",
    "AndroidADBDriver",
    "AndroidEmulatorDriver",
    "IOSWDADriver",
    "create_driver",
]
