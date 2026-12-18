"""最近一次全局扫描的结果（界面精简格式）存盘：应用启动时直接拿来用，不再全盘重扫。

只存界面发起的全局扫描（启动 / 手动重扫 / 治理后带回的 scan），自定义目录的扫描口径不同，不存。
版本号、格式或扫描规则签名（history.rules_signature）变了就作废，读不出来也当没扫过，界面会自己重扫。
开发时版本号常年不变，但规则一改签名就变，启动时会自动重扫一次。
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from . import __version__, config, history

FILENAME = "last-scan.json"
FORMAT = 1


def _path() -> Path:
    return config.data_dir() / FILENAME


def _rules() -> Optional[str]:
    """当前扫描规则的签名；算不出来返回 None（此时存下的结果也会被当成作废）。"""
    try:
        return history.rules_signature()
    except Exception:  # noqa: BLE001 - 签名只是作废依据，算不出来不影响扫描
        return None


def save(result: dict[str, Any]) -> None:
    """原子写入：先写临时文件再 os.replace，写到一半失败不会留下半个文件。"""
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"format": FORMAT, "version": __version__, "rules": _rules(), "scanned_at": result.get("scanned_at", time.time()), "result": result}
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".last-scan.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, default=str)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load() -> Optional[dict[str, Any]]:
    """读出上次的扫描结果（附 scanned_at）；没扫过、文件坏了、版本不一致都返回 None。"""
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("version") != __version__:
        return None
    rules = _rules()
    if rules is None or data.get("rules") != rules:  # 规则改过：旧结果按旧规则算的，作废重扫
        return None
    r = data.get("result")
    if not isinstance(r, dict) or not isinstance(r.get("skills"), list) or not isinstance(r.get("issues"), list):
        return None
    return {**r, "scanned_at": data.get("scanned_at")}
