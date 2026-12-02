'''扫描进度：按真实处理量上报，供界面显示进度条、当前步骤和剩余时间。

做法：引擎在各阶段调用 stage() / tick()，这里记录当前阶段和阶段内完成量。
各阶段的权重（预计耗时）取自上一次同类扫描的实测；没有记录就用本机实测的默认值（全局扫描冷缓存约 57 秒）。
没有 tracker 时 stage() / tick() 是空操作，不影响 CLI 和测试；只有发起扫描的那个线程的调用才计入，别的请求不会串进来。
'''
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Optional

from . import config

ORDER = ('scan', 'merge', 'rules', 'dups', 'security')
_GLOBAL_DEFAULT = {'scan': 5.5, 'merge': 0.6, 'rules': 0.6, 'dups': 16.4, 'security': 34.0}
_LOCAL_DEFAULT = {k: 0.4 for k in ORDER}
_MIN_WEIGHT = 0.2

_lock = threading.Lock()
_current: Optional['Tracker'] = None


def _timing_path():
    return config.data_dir() / 'scan-timing.json'


def _load() -> dict[str, Any]:
    try:
        data = json.loads(_timing_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(data: dict[str, Any]) -> None:
    try:
        p = _timing_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix='.timing.', suffix='.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(tmp, str(p))
    except OSError:
        pass   # 记不下来只是下次估得不准，不影响扫描


class Tracker:
    def __init__(self, mode: str):
        self.mode = mode
        self.owner = threading.get_ident()
        saved = _load().get(mode)
        saved = saved if isinstance(saved, dict) else {}
        defaults = _GLOBAL_DEFAULT if mode == 'global' else _LOCAL_DEFAULT
        self.weights: dict[str, float] = {}
        for k in ORDER:
            try:
                v = float(saved.get(k, defaults[k]))
            except (TypeError, ValueError):
                v = defaults[k]
            self.weights[k] = max(v, _MIN_WEIGHT)
        self.first_run = mode == 'global' and not saved   # 第一次全量扫描没有历史可参考，界面要提示会慢一些
        self.t0 = time.time()
        self.stage_key: Optional[str] = None
        self.stage_t0 = self.t0
        self.done = 0
        self.total = 1
        self.state = 'running'
        self.durations: dict[str, float] = {}
        self.units: dict[str, float] = {}   # 阶段本次的工作量（如要真扫的字节数）
        self.rates: dict[str, Any] = saved.get('rate') if isinstance(saved.get('rate'), dict) else {}   # 上次实测的「每单位工作量耗时」
        self._pct_max = 0.0               # 百分比只增不减
        self._end: Optional[float] = None  # 平滑后的预计结束时刻，避免剩余时间来回跳

    def enter(self, key: Optional[str]) -> None:
        if key == self.stage_key:
            return
        now = time.time()
        if self.stage_key:
            self.durations[self.stage_key] = self.durations.get(self.stage_key, 0.0) + now - self.stage_t0
        self.stage_key = key
        self.stage_t0 = now
        self.done = 0
        self.total = 1

    def set_units(self, key: str, n: float) -> None:
        '''告知某阶段本次的工作量。有历史速率就用「速率 × 工作量」估这一阶段，比直接沿用上次耗时准（缓存冷热差几十倍）。'''
        self.units[key] = n
        try:
            rate = float(self.rates.get(key, 0))
        except (TypeError, ValueError):
            rate = 0.0
        if rate > 0:
            self.weights[key] = max(rate * n, _MIN_WEIGHT)

    def snapshot(self) -> dict[str, Any]:
        now = time.time()
        w = self.weights
        total_w = sum(w.values())
        key = self.stage_key if self.stage_key in ORDER else None
        idx = ORDER.index(key) if key else -1
        frac = min(1.0, max(0.0, self.done / self.total)) if self.total else 0.0
        if self.state == 'done':
            pct, eta = 1.0, 0.0
        elif key is None:
            pct, eta = 0.0, total_w
        else:
            before = sum(w[k] for k in ORDER[:idx])
            pct = min(0.99, (before + w[key] * frac) / total_w)
            stage_el = now - self.stage_t0
            # 阶段内已经有一段实测速度就按实测外推，比历史权重准（缓存冷热会让同一阶段差几十倍）
            if frac > 0.05 and stage_el > 0.5:
                stage_rem = stage_el * (1 - frac) / frac
            else:
                stage_rem = w[key] * (1 - frac)
            eta = stage_rem + sum(w[k] for k in ORDER[idx + 1:])
        if self.state == 'running':
            end = now + eta
            self._end = end if self._end is None else 0.75 * self._end + 0.25 * end
            eta = max(0.0, self._end - now)
            pct = max(pct, self._pct_max)
            self._pct_max = pct
        return {
            'state': self.state,
            'stage': key,
            'stage_index': idx + 1 if key else 0,
            'stage_count': len(ORDER),
            'pct': round(pct, 4),
            'elapsed_s': round(now - self.t0, 1),
            'eta_s': None if self.state == 'error' else round(eta, 1),
            'expected_s': round(total_w, 1),
            'first_run': self.first_run,
        }

    def close(self, ok: bool) -> None:
        self.enter(None)
        self.state = 'done' if ok else 'error'
        if ok and self.durations:
            data = _load()
            cur = data.get(self.mode)
            cur = cur if isinstance(cur, dict) else {}
            cur.update({k: round(v, 2) for k, v in self.durations.items()})
            rates = cur.get('rate') if isinstance(cur.get('rate'), dict) else {}
            for k, n in self.units.items():
                if n > 0 and self.durations.get(k, 0.0) > 0.5:   # 太短的阶段测不准速率，不更新
                    rates[k] = self.durations[k] / n
            cur['rate'] = rates
            data[self.mode] = cur
            _save(data)


def begin(mode: str = 'local') -> Tracker:
    global _current
    with _lock:
        _current = Tracker(mode)
        return _current


def end(ok: bool = True) -> None:
    with _lock:
        t = _current
    if t is not None and t.owner == threading.get_ident() and t.state == 'running':
        t.close(ok)


def stage(key: str) -> None:
    t = _current
    if t is not None and t.owner == threading.get_ident():
        t.enter(key)


def tick(done: float, total: float) -> None:
    t = _current
    if t is not None and t.owner == threading.get_ident():
        t.done = done
        t.total = total


def units(key: str, n: float) -> None:
    t = _current
    if t is not None and t.owner == threading.get_ident():
        t.set_units(key, n)


def snapshot() -> dict[str, Any]:
    t = _current
    if t is None:
        return {'state': 'idle', 'stage': None, 'stage_index': 0, 'stage_count': len(ORDER), 'pct': 0.0,
                'elapsed_s': 0.0, 'eta_s': None, 'expected_s': 0.0, 'first_run': False}
    return t.snapshot()
