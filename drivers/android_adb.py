"""安卓真机 ADB 驱动。

通过标准 ADB 命令实现内存直出截图（无需写手机存储）和触控模拟。
支持 USB 调试连接以及无线调试连接。
"""

from __future__ import annotations

import logging
import subprocess
from typing import List, Optional

import cv2
import numpy as np

from .base import DeviceDriver

logger = logging.getLogger(__name__)


class AndroidADBDriver(DeviceDriver):
    """安卓真机 ADB 控制驱动。"""

    platform_name = "android"

    def __init__(self, adb_path: str = "adb", serial: str = "") -> None:
        self.adb_path = adb_path or "adb"
        self.serial = serial.strip()

    def _build_cmd(self, *args: str) -> List[str]:
        cmd = [self.adb_path]
        if self.serial:
            cmd.extend(["-s", self.serial])
        cmd.extend(args)
        return cmd

    def _run_adb(self, *args: str, timeout: int = 15) -> subprocess.CompletedProcess:
        cmd = self._build_cmd(*args)
        try:
            return subprocess.run(
                cmd,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"找不到 ADB 可执行文件 '{self.adb_path}'。请安装 Android Platform-Tools 并将其加入系统 PATH，"
                "或在 config.yaml 中配置正确的 adb_path。"
            ) from exc

    def list_devices(self) -> List[str]:
        """列出当前所有在线（device 状态）的 ADB 设备序列号。"""
        proc = subprocess.run(
            [self.adb_path, "devices"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"执行 adb devices 失败: {proc.stderr.strip()}")

        devices: List[str] = []
        for line in proc.stdout.splitlines()[1:]:
            line = line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                devices.append(parts[0])
        return devices

    def connect(self) -> None:
        devices = self.list_devices()
        if not devices:
            raise RuntimeError(
                "未检测到任何在线的安卓设备。请确认手机已开启“开发者选项 -> USB 调试”，并允许电脑调试授权。"
            )

        if self.serial:
            if self.serial not in devices:
                raise RuntimeError(
                    f"指定的设备 '{self.serial}' 未在线。当前在线设备: {devices}"
                )
        else:
            self.serial = devices[0]

        logger.info("安卓 ADB 驱动已连接设备: %s", self.serial)

    def screenshot(self) -> np.ndarray:
        proc = self._run_adb("exec-out", "screencap", "-p", timeout=15)
        if proc.returncode != 0 or not proc.stdout:
            err = proc.stderr.decode("utf-8", errors="ignore").strip()
            raise RuntimeError(f"ADB 截屏失败 (设备 {self.serial}): {err}")

        img_array = np.frombuffer(proc.stdout, dtype=np.uint8)
        img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError("ADB 截屏数据解码失败，请检查设备连接或 ADB 版本。")
        return img

    def tap(self, x: int, y: int) -> None:
        proc = self._run_adb("shell", "input", "tap", str(int(x)), str(int(y)))
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="ignore").strip()
            raise RuntimeError(f"ADB 点击失败 ({x}, {y}): {err}")

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        proc = self._run_adb(
            "shell",
            "input",
            "swipe",
            str(int(x1)),
            str(int(y1)),
            str(int(x2)),
            str(int(y2)),
            str(int(duration_ms)),
        )
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="ignore").strip()
            raise RuntimeError(f"ADB 滑动失败: {err}")
