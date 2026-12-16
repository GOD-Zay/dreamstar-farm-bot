"""配置加载与管理模块。"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict

import yaml

logger = logging.getLogger(__name__)


def load_config(config_path: str | Path = "config.yaml") -> Dict[str, Any]:
    """加载 YAML 配置文件。若 config.yaml 不存在，则自动回退读取 config.example.yaml。"""
    path = Path(config_path)
    if not path.exists():
        fallback = path.parent / "config.example.yaml"
        if fallback.exists():
            logger.warning(
                "未找到 %s，已自动使用模板配置 %s（建议复制一份为 config.yaml 进行个性化配置）。",
                path,
                fallback,
            )
            path = fallback
        else:
            raise FileNotFoundError(f"找不到配置文件: {path}")

    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data
