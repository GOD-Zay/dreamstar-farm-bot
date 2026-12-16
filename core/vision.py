"""OpenCV 图像识别引擎。

特性：
- 兼容 Windows 中文路径的图片读取与保存（避免 cv2.imread/imwrite 中文乱码失败）
- 支持单点最佳匹配（find_one）与多点去重匹配（find_all）
- 支持按平台子目录（templates/<platform>/）加载模板并缓存
- 支持保存带识别框与置信度的调试图到 debug/
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MatchResult:
    """模板匹配命中结果。"""

    template_name: str
    x: int  # 中心点 X
    y: int  # 中心点 Y
    width: int
    height: int
    score: float

    @property
    def box(self) -> Tuple[int, int, int, int]:
        """返回 (x1, y1, x2, y2) 边界框。"""
        half_w = self.width // 2
        half_h = self.height // 2
        return (
            self.x - half_w,
            self.y - half_h,
            self.x + half_w,
            self.y + half_h,
        )


def imread_unicode(path: Path) -> Optional[np.ndarray]:
    """支持中文路径读取图片，返回 BGR 格式图像。"""
    if not path.exists():
        return None
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def imwrite_unicode(path: Path, image: np.ndarray) -> bool:
    """支持中文路径保存图片。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    ext = path.suffix or ".png"
    ok, encoded = cv2.imencode(ext, image)
    if not ok:
        return False
    encoded.tofile(str(path))
    return True


class VisionEngine:
    """基于 OpenCV 模板匹配的视觉识别引擎。"""

    def __init__(
        self,
        template_dir: str | Path,
        platform: str,
        threshold: float = 0.82,
        grayscale: bool = False,
        min_distance_px: int = 30,
        debug_dir: str | Path = "debug",
        save_debug: bool = False,
    ) -> None:
        self.template_root = Path(template_dir)
        self.platform = platform
        self.platform_dir = self.template_root / platform
        self.threshold = threshold
        self.grayscale = grayscale
        self.min_distance_px = min_distance_px
        self.debug_dir = Path(debug_dir)
        self.save_debug = save_debug
        self._cache: Dict[str, Optional[np.ndarray]] = {}

    def clear_cache(self) -> None:
        self._cache.clear()

    def _resolve_template_path(self, name: str) -> Path:
        filename = name if name.lower().endswith(".png") else f"{name}.png"
        platform_path = self.platform_dir / filename
        if platform_path.exists():
            return platform_path
        # 若平台目录没有，尝试根目录通用模板
        return self.template_root / filename

    def load_template(self, name: str) -> Optional[np.ndarray]:
        if name in self._cache:
            return self._cache[name]

        path = self._resolve_template_path(name)
        img = imread_unicode(path)
        if img is None:
            logger.debug("未找到模板图片: %s (已检查 %s)", name, path)
            self._cache[name] = None
            return None

        self._cache[name] = img
        return img

    def _prepare(self, img: np.ndarray) -> np.ndarray:
        if self.grayscale and img.ndim == 3:
            return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return img

    def find_one(
        self,
        screenshot: np.ndarray,
        template_name: str,
        threshold: Optional[float] = None,
    ) -> Optional[MatchResult]:
        """在截图中查找指定模板的最佳匹配。"""
        tpl = self.load_template(template_name)
        if tpl is None:
            return None

        th = self.threshold if threshold is None else threshold
        src = self._prepare(screenshot)
        needle = self._prepare(tpl)

        sh, sw = src.shape[:2]
        nh, nw = needle.shape[:2]
        if nh > sh or nw > sw:
            logger.warning(
                "模板 '%s' (%dx%d) 大于当前截图 (%dx%d)，跳过匹配。",
                template_name,
                nw,
                nh,
                sw,
                sh,
            )
            return None

        res = cv2.matchTemplate(src, needle, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val < th:
            return None

        cx = int(max_loc[0] + nw // 2)
        cy = int(max_loc[1] + nh // 2)
        match = MatchResult(
            template_name=template_name,
            x=cx,
            y=cy,
            width=nw,
            height=nh,
            score=float(max_val),
        )
        if self.save_debug:
            self.save_debug_image(screenshot, [match], tag=f"one_{template_name}")
        return match

    def find_all(
        self,
        screenshot: np.ndarray,
        template_name: str,
        threshold: Optional[float] = None,
        max_count: int = 30,
    ) -> List[MatchResult]:
        """在截图中查找指定模板的所有非重叠匹配，按置信度从高到低排序。"""
        tpl = self.load_template(template_name)
        if tpl is None:
            return []

        th = self.threshold if threshold is None else threshold
        src = self._prepare(screenshot)
        needle = self._prepare(tpl)

        sh, sw = src.shape[:2]
        nh, nw = needle.shape[:2]
        if nh > sh or nw > sw:
            return []

        res = cv2.matchTemplate(src, needle, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(res >= th)
        if len(xs) == 0:
            return []

        candidates = [
            (float(res[y, x]), int(x + nw // 2), int(y + nh // 2))
            for y, x in zip(ys, xs)
        ]
        candidates.sort(key=lambda item: item[0], reverse=True)

        matches: List[MatchResult] = []
        for score, cx, cy in candidates:
            if any(
                math.hypot(cx - m.x, cy - m.y) < self.min_distance_px
                for m in matches
            ):
                continue
            matches.append(
                MatchResult(
                    template_name=template_name,
                    x=cx,
                    y=cy,
                    width=nw,
                    height=nh,
                    score=score,
                )
            )
            if len(matches) >= max_count:
                break

        if self.save_debug and matches:
            self.save_debug_image(screenshot, matches, tag=f"all_{template_name}")
        return matches

    def save_debug_image(
        self,
        screenshot: np.ndarray,
        matches: List[MatchResult],
        tag: str = "match",
    ) -> Path:
        """在截图上绘制匹配框并保存到 debug 目录，便于排查识别问题。"""
        canvas = screenshot.copy()
        for m in matches:
            x1, y1, x2, y2 = m.box
            cv2.rectangle(canvas, (x1, y1), (x2, y2), (0, 255, 0), 2)
            cv2.circle(canvas, (m.x, m.y), 4, (0, 0, 255), -1)
            label = f"{m.template_name} {m.score:.2f}"
            cv2.putText(
                canvas,
                label,
                (max(x1, 0), max(y1 - 6, 15)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (0, 255, 0),
                2,
            )

        ts = time.strftime("%Y%m%d_%H%M%S")
        out_path = self.debug_dir / f"{ts}_{self.platform}_{tag}.png"
        imwrite_unicode(out_path, canvas)
        return out_path
