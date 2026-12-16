"""iPhone (iOS) WebDriverAgent 驱动。

通过标准 WebDriverAgent (WDA) HTTP API 控制 iPhone（无需越狱）：
- 使用电脑端 tidevice / pymobiledevice3 将手机上运行的 WDA 转发到本地端口（默认 http://127.0.0.1:8100）。
- 自动处理 Retina 屏幕逻辑坐标与截图实际像素之间的缩放比例换算。
"""

from __future__ import annotations

import base64
import logging
from typing import Optional, Tuple

import cv2
import numpy as np
import requests

from .base import DeviceDriver

logger = logging.getLogger(__name__)


class IOSWDADriver(DeviceDriver):
    """iPhone (iOS) WDA 驱动。"""

    platform_name = "ios"

    def __init__(
        self,
        wda_url: str = "http://127.0.0.1:8100",
        timeout_sec: int = 10,
        scale_mode: str = "auto",
    ) -> None:
        self.wda_url = wda_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self.scale_mode = scale_mode
        self.session_id: Optional[str] = None
        self._scale_x: float = 1.0
        self._scale_y: float = 1.0
        self._http = requests.Session()

    def connect(self) -> None:
        try:
            resp = self._http.get(f"{self.wda_url}/status", timeout=self.timeout_sec)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            raise RuntimeError(
                f"无法连接到 iPhone WDA 服务 ({self.wda_url})。\n"
                "请先在电脑终端运行 tidevice wdaproxy -B <你的WDA BundleID> --port 8100，"
                "确认浏览器打开 http://127.0.0.1:8100/status 返回正常后再重试。"
            ) from exc

        self.session_id = data.get("sessionId")
        if not self.session_id:
            self.session_id = self._create_session()

        self._calibrate_scale()
        logger.info(
            "iPhone WDA 驱动已连接 (%s)，session=%s，坐标缩放=(%.2f, %.2f)",
            self.wda_url,
            self.session_id,
            self._scale_x,
            self._scale_y,
        )

    def _create_session(self) -> str:
        resp = self._http.post(
            f"{self.wda_url}/session",
            json={"capabilities": {}},
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        payload = resp.json()
        sid = payload.get("sessionId") or payload.get("value", {}).get("sessionId")
        if not sid:
            raise RuntimeError(f"创建 WDA Session 失败，返回: {payload}")
        return sid

    def _get_logical_window_size(self) -> Optional[Tuple[int, int]]:
        if not self.session_id:
            return None
        try:
            resp = self._http.get(
                f"{self.wda_url}/session/{self.session_id}/window/size",
                timeout=self.timeout_sec,
            )
            resp.raise_for_status()
            val = resp.json().get("value", {})
            w, h = int(val.get("width", 0)), int(val.get("height", 0))
            if w > 0 and h > 0:
                return w, h
        except Exception as exc:
            logger.warning("获取 iOS 逻辑窗口尺寸失败，将默认使用 1:1 缩放: %s", exc)
        return None

    def _calibrate_scale(self) -> None:
        if self.scale_mode != "auto":
            try:
                factor = float(self.scale_mode)
                self._scale_x = factor
                self._scale_y = factor
                return
            except ValueError:
                pass

        logical = self._get_logical_window_size()
        if not logical:
            self._scale_x = 1.0
            self._scale_y = 1.0
            return

        img = self.screenshot()
        img_h, img_w = img.shape[:2]
        log_w, log_h = logical
        self._scale_x = img_w / float(log_w)
        self._scale_y = img_h / float(log_h)

    def screenshot(self) -> np.ndarray:
        resp = self._http.get(f"{self.wda_url}/screenshot", timeout=self.timeout_sec)
        resp.raise_for_status()
        b64_data = resp.json().get("value")
        if not b64_data:
            raise RuntimeError("WDA 截屏返回空数据。")

        raw = base64.b64decode(b64_data)
        img_array = np.frombuffer(raw, dtype=np.uint8)
        img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError("WDA 截屏解码失败。")
        return img

    def _to_logical(self, x: int, y: int) -> Tuple[int, int]:
        lx = int(round(x / max(self._scale_x, 0.1)))
        ly = int(round(y / max(self._scale_y, 0.1)))
        return lx, ly

    def tap(self, x: int, y: int) -> None:
        if not self.session_id:
            self.connect()
        lx, ly = self._to_logical(x, y)
        resp = self._http.post(
            f"{self.wda_url}/session/{self.session_id}/wda/tap/0",
            json={"x": lx, "y": ly},
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        if not self.session_id:
            self.connect()
        lx1, ly1 = self._to_logical(x1, y1)
        lx2, ly2 = self._to_logical(x2, y2)
        resp = self._http.post(
            f"{self.wda_url}/session/{self.session_id}/wda/dragfromtoforduration",
            json={
                "fromX": lx1,
                "fromY": ly1,
                "toX": lx2,
                "toY": ly2,
                "duration": max(duration_ms / 1000.0, 0.1),
            },
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()

    def close(self) -> None:
        self._http.close()
