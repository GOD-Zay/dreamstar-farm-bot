"""OpenCV 图像识别引擎。

特性：
- 兼容 Windows 中文路径的图片读取与保存（避免 cv2.imread/imwrite 中文乱码失败）
- 支持单点最佳匹配（find_one）、多点去重匹配（find_all）与多候选竞争分类（classify_best）
- 支持 Canny 边缘特征匹配（edge=True），免疫 3D 动态背景对半透明 UI 按钮的颜色干扰
- 支持自适应分辨率缩放（reference_height=939），游戏窗口缩放后自动按比例缩放模板
- 支持保存调试标注图到 debug/，并自动按 max_debug_images 上限清理旧图，防止占满硬盘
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

ROI = Tuple[int, int, int, int]  # (x1, y1, x2, y2)


@dataclass(frozen=True)
class MatchResult:
    """模板匹配命中结果（坐标始终为整张截图坐标系）。"""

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
        threshold: float = 0.80,
        grayscale: bool = False,
        min_distance_px: int = 30,
        debug_dir: str | Path = "debug",
        save_debug: bool = False,
        max_debug_images: int = 10,
        reference_height: int = 0,
    ) -> None:
        self.template_root = Path(template_dir)
        self.platform = platform
        self.platform_dir = self.template_root / platform
        self.threshold = threshold
        self.grayscale = grayscale
        self.min_distance_px = min_distance_px
        self.debug_dir = Path(debug_dir)
        self.save_debug = save_debug
        self.max_debug_images = max(1, int(max_debug_images))
        self.reference_height = int(reference_height)
        self._cache: Dict[str, Optional[np.ndarray]] = {}
        self._scaled_cache: Dict[Tuple[str, int], np.ndarray] = {}

    def clear_cache(self) -> None:
        self._cache.clear()
        self._scaled_cache.clear()

    def _resolve_template_path(self, name: str) -> Path:
        filename = name if name.lower().endswith(".png") else f"{name}.png"
        platform_path = self.platform_dir / filename
        if platform_path.exists():
            return platform_path
        return self.template_root / filename

    def load_template(self, name: str, screen_height: int = 0) -> Optional[np.ndarray]:
        if name not in self._cache:
            path = self._resolve_template_path(name)
            img = imread_unicode(path)
            if img is None:
                logger.debug("未找到模板图片: %s (已检查 %s)", name, path)
            self._cache[name] = img

        base_tpl = self._cache[name]
        if base_tpl is None:
            return None

        if (
            self.reference_height > 0
            and screen_height > 0
            and abs(screen_height - self.reference_height) > 15
        ):
            key = (name, screen_height)
            if key not in self._scaled_cache:
                scale = screen_height / float(self.reference_height)
                nh = max(8, int(round(base_tpl.shape[0] * scale)))
                nw = max(8, int(round(base_tpl.shape[1] * scale)))
                self._scaled_cache[key] = cv2.resize(
                    base_tpl, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
                )
            return self._scaled_cache[key]

        return base_tpl

    def _prepare(self, img: np.ndarray, edge: bool = False) -> np.ndarray:
        if edge:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
            return cv2.Canny(gray, 60, 150)
        if self.grayscale and img.ndim == 3:
            return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return img

    @staticmethod
    def _crop_roi(screenshot: np.ndarray, roi: Optional[ROI]) -> Tuple[np.ndarray, int, int]:
        if roi is None:
            return screenshot, 0, 0
        h, w = screenshot.shape[:2]
        x1 = max(0, min(w, int(roi[0])))
        y1 = max(0, min(h, int(roi[1])))
        x2 = max(x1, min(w, int(roi[2])))
        y2 = max(y1, min(h, int(roi[3])))
        return screenshot[y1:y2, x1:x2], x1, y1

    def find_one(
        self,
        screenshot: np.ndarray,
        template_name: str,
        threshold: Optional[float] = None,
        roi: Optional[ROI] = None,
        edge: bool = False,
    ) -> Optional[MatchResult]:
        """在截图（或指定 ROI 区域）中查找指定模板的最佳匹配。"""
        full_h = screenshot.shape[0]
        tpl = self.load_template(template_name, screen_height=full_h)
        if tpl is None:
            return None

        th = self.threshold if threshold is None else threshold
        sub_img, off_x, off_y = self._crop_roi(screenshot, roi)
        src = self._prepare(sub_img, edge=edge)
        needle = self._prepare(tpl, edge=edge)

        sh, sw = src.shape[:2]
        nh, nw = needle.shape[:2]
        if nh > sh or nw > sw or sh == 0 or sw == 0:
            return None

        res = cv2.matchTemplate(src, needle, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val < th:
            return None

        cx = int(off_x + max_loc[0] + nw // 2)
        cy = int(off_y + max_loc[1] + nh // 2)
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

    def classify_best(
        self,
        screenshot: np.ndarray,
        template_names: List[str],
        threshold: float = 0.35,
        roi: Optional[ROI] = None,
        edge: bool = True,
    ) -> Optional[MatchResult]:
        """在多个候选模板中找出得分最高且超过阈值的唯一最佳状态。"""
        best: Optional[MatchResult] = None
        for name in template_names:
            m = self.find_one(screenshot, name, threshold=threshold, roi=roi, edge=edge)
            if m is not None and (best is None or m.score > best.score):
                best = m
        return best

    def find_all(
        self,
        screenshot: np.ndarray,
        template_name: str,
        threshold: Optional[float] = None,
        max_count: int = 30,
        roi: Optional[ROI] = None,
        edge: bool = False,
    ) -> List[MatchResult]:
        """在截图（或指定 ROI 区域）中查找指定模板的所有非重叠匹配。"""
        full_h = screenshot.shape[0]
        tpl = self.load_template(template_name, screen_height=full_h)
        if tpl is None:
            return []

        th = self.threshold if threshold is None else threshold
        sub_img, off_x, off_y = self._crop_roi(screenshot, roi)
        src = self._prepare(sub_img, edge=edge)
        needle = self._prepare(tpl, edge=edge)

        sh, sw = src.shape[:2]
        nh, nw = needle.shape[:2]
        if nh > sh or nw > sw or sh == 0 or sw == 0:
            return []

        res = cv2.matchTemplate(src, needle, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(res >= th)
        if len(xs) == 0:
            return []

        candidates = [
            (float(res[y, x]), int(off_x + x + nw // 2), int(off_y + y + nh // 2))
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

    def _prune_debug_dir(self) -> None:
        """按修改时间清理超出 max_debug_images 上限的旧调试图片，防止占用硬盘。"""
        if not self.debug_dir.exists():
            return
        files = sorted(
            self.debug_dir.glob("*.png"),
            key=lambda p: p.stat().st_mtime,
        )
        excess = len(files) - self.max_debug_images
        for old_file in files[: max(0, excess)]:
            try:
                old_file.unlink()
            except OSError:
                pass

    def save_debug_image(
        self,
        screenshot: np.ndarray,
        matches: List[MatchResult],
        tag: str = "match",
    ) -> Path:
        """在截图上绘制匹配框并保存到 debug 目录，自动维持文件数上限。"""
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
        self._prune_debug_dir()
        return out_path
