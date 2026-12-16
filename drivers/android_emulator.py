"""Windows 安卓模拟器驱动（MuMu / 雷电 / 蓝叠 / 夜神）。

基于 AndroidADBDriver 扩展，自动尝试连接常见安卓模拟器的默认 ADB 端口。
"""

from __future__ import annotations

import logging
import subprocess
from typing import Dict, List

from .android_adb import AndroidADBDriver

logger = logging.getLogger(__name__)

# 常见 Windows 安卓模拟器的默认本地 ADB 端口
EMULATOR_PORTS: Dict[str, List[int]] = {
    "mumu": [16384, 7555, 16416],
    "ldplayer": [5555, 5557, 5559],
    "bluestacks": [5555, 5565, 5575],
    "nox": [62001, 62025],
}


class AndroidEmulatorDriver(AndroidADBDriver):
    """Windows 安卓模拟器控制驱动。"""

    platform_name = "emulator"

    def __init__(
        self,
        adb_path: str = "adb",
        emulator_type: str = "auto",
        serial: str = "",
    ) -> None:
        super().__init__(adb_path=adb_path, serial=serial)
        self.emulator_type = (emulator_type or "auto").lower().strip()

    def _try_adb_connect(self, target: str) -> bool:
        try:
            proc = subprocess.run(
                [self.adb_path, "connect", target],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"找不到 ADB 可执行文件 '{self.adb_path}'。请安装 Android Platform-Tools 或配置模拟器自带的 adb.exe 路径。"
            ) from exc

        output = (proc.stdout + proc.stderr).lower()
        return "connected" in output and "unable" not in output and "cannot" not in output

    def _candidate_targets(self) -> List[str]:
        if self.serial:
            return [self.serial]

        ports: List[int] = []
        if self.emulator_type in EMULATOR_PORTS:
            ports.extend(EMULATOR_PORTS[self.emulator_type])
        else:
            for plist in EMULATOR_PORTS.values():
                for p in plist:
                    if p not in ports:
                        ports.append(p)
        return [f"127.0.0.1:{p}" for p in ports]

    def connect(self) -> None:
        # 1. 先检查是否已有在线设备
        existing = self.list_devices()
        if self.serial and self.serial in existing:
            logger.info("模拟器已在线: %s", self.serial)
            return

        if not self.serial:
            # 优先匹配 emulator-* 或 127.0.0.1:*
            for dev in existing:
                if dev.startswith("127.0.0.1:") or dev.startswith("emulator-"):
                    self.serial = dev
                    logger.info("自动选中已在线的模拟器设备: %s", self.serial)
                    return

        # 2. 自动尝试 adb connect 常见模拟器端口
        for target in self._candidate_targets():
            logger.debug("尝试连接模拟器 ADB 地址: %s", target)
            if self._try_adb_connect(target):
                online = self.list_devices()
                if target in online:
                    self.serial = target
                    logger.info("成功连接安卓模拟器: %s", self.serial)
                    return

        raise RuntimeError(
            "未能自动连接到安卓模拟器。请确认：\n"
            "1. 模拟器已启动并开启了设置中的“ADB 调试”；\n"
            "2. 或在 config.yaml 的 drivers.emulator.serial 中手动填写模拟器端口（如 127.0.0.1:16384）。"
        )
