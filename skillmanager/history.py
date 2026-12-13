"""健康度历史：每次全局扫描后记一条快照，界面据此画环比和趋势。

只存原始计数（每种「问题组合」各有几个 skill），不存算好的分数：分数由界面按同一套权重现算，
以后改权重，历史分数也会按新口径重算。文件是 ~/.skill-manager/health-history.jsonl，一行一条。

去重：同一天内容没变就不记；同一天的普通扫描只留最后一次；治理（修复 / 收拢 / 恢复备份）之后的那次扫描单独保留。
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Optional

from . import config
from .models import SEVERITY_NAMES

FILENAME = "health-history.jsonl"
MAX_ENTRIES = 400
WINDOW_DAYS = 30
REASONS = ("scan", "fix", "hub", "restore")

_lock = threading.Lock()
_pending: Optional[str] = None
_rules_sig: Optional[str] = None


def path() -> Path:
    return config.data_dir() / FILENAME


def rules_signature() -> str:
    """检查规则的签名：规则目录或安全规则一变，签名就变，界面据此标出「规则更新」。"""
    global _rules_sig
    if _rules_sig is None:
        from .catalog import RULES
        from .hidden import RULES_SIG as _HIDDEN_SIG
        from .security import _RULES_SIG
        blob = json.dumps(RULES, sort_keys=True, ensure_ascii=False, default=str) + _RULES_SIG + _HIDDEN_SIG
        _rules_sig = hashlib.sha1(blob.encode("utf-8")).hexdigest()[:12]
    return _rules_sig


def mark(reason: str) -> None:
    """治理写盘后调用：下一次全局扫描记成这个原因（fix / hub / restore）。"""
    global _pending
    if reason in REASONS:
        _pending = reason


def signatures(skills: Iterable[Any], issues: Iterable[Any]) -> list:
    """[[[[rule, severity], ...], skill 数], ...]：没有问题的 skill 不记，数量 = total 减去各组之和。"""
    pairs: dict[str, set] = {}
    for issue in issues:
        sev = SEVERITY_NAMES.get(issue.severity, "info")
        for sid in issue.skill_ids:
            pairs.setdefault(sid, set()).add((issue.rule, sev))
    counter: Counter = Counter()
    for s in skills:
        p = pairs.get(s.id)
        if p:
            counter[tuple(sorted(p))] += 1
    return sorted(([[list(x) for x in k], n] for k, n in counter.items()), key=lambda x: (-x[1], x[0]))


def _read() -> list[dict]:
    try:
        text = path().read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and isinstance(e.get("at"), str) and isinstance(e.get("total"), int) and isinstance(e.get("sigs"), list):
            out.append(e)
    return out


def _write(entries: list[dict]) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # 临时文件用随机名：固定的 .tmp 在两个写者同时写时会被对方改名走，另一个报 FileNotFoundError
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".history.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n" for e in entries))
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def window(entries: list[dict], now: datetime) -> list[dict]:
    """近 WINDOW_DAYS 天的记录，再加窗口前最后一条（环比可能要和它比）。"""
    cutoff = (now.date() - timedelta(days=WINDOW_DAYS)).isoformat()
    idx = next((i for i, e in enumerate(entries) if e["at"][:10] >= cutoff), len(entries))
    return entries[max(idx - 1, 0):]


def record(skills: list[Any], issues: list[Any], now: Optional[datetime] = None) -> list[dict]:
    """记一条快照，返回界面要用的那段历史。"""
    global _pending
    now = now or datetime.now().astimezone()
    with _lock, config.file_lock(path()):  # 读改写整段互斥，CLI 和界面同时扫描时不会互相覆盖快照
        reason = _pending or "scan"
        _pending = None
        entry = {
            "at": now.isoformat(timespec="seconds"),
            "reason": reason,
            "rules": rules_signature(),
            "total": len(skills),
            "sigs": signatures(skills, issues),
        }
        entries = _read()
        last = entries[-1] if entries else None
        same_day = last is not None and last["at"][:10] == entry["at"][:10]
        unchanged = same_day and all(last.get(k) == entry[k] for k in ("rules", "total", "sigs"))
        if not unchanged:
            if same_day and reason == "scan" and last.get("reason") == "scan":
                entries[-1] = entry
            else:
                entries.append(entry)
            entries = entries[-MAX_ENTRIES:]
            _write(entries)
        return window(entries, now)
