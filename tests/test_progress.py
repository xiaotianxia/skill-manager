"""扫描进度：百分比单调、不串线程、耗时记录被下一次估算采用、run_scan 结束后状态为 done。"""
from __future__ import annotations

import threading

from skillmanager import progress


def test_noop_without_tracker():
    progress._current = None
    progress.stage('scan')
    progress.tick(1, 2)   # 没有 tracker 时不报错
    assert progress.snapshot()['state'] == 'idle'


def test_pct_is_monotonic_and_bounded():
    progress.begin('global')
    last = -1.0
    for key in progress.ORDER:
        progress.stage(key)
        for i in range(0, 11):
            progress.tick(i, 10)
            p = progress.snapshot()['pct']
            assert last <= p <= 0.99
            last = p
    progress.end(True)
    snap = progress.snapshot()
    assert snap['state'] == 'done' and snap['pct'] == 1.0 and snap['eta_s'] == 0.0


def test_other_thread_is_ignored():
    progress.begin('global')
    progress.stage('scan')

    def other():
        progress.stage('dups')
        progress.tick(5, 10)

    th = threading.Thread(target=other)
    th.start()
    th.join()
    snap = progress.snapshot()
    assert snap['stage'] == 'scan'
    progress.end(False)
    assert progress.snapshot()['state'] == 'error'


def test_timing_is_saved_and_reused():
    first = progress.begin('global')
    assert first.first_run
    progress.stage('scan')
    progress.stage('dups')
    progress.end(True)
    second = progress.begin('global')
    assert not second.first_run                   # 有了历史记录，不再提示首次
    assert second.weights['scan'] >= 0.2
    progress.end(False)


def test_eta_extrapolates_from_observed_speed(monkeypatch):
    t = progress.begin('global')
    progress.stage('security')
    t.stage_t0 -= 10          # 这个阶段已经跑了 10 秒
    progress.tick(50, 100)    # 完成一半 -> 这一阶段还要约 10 秒
    snap = progress.snapshot()
    assert 9 <= snap['eta_s'] <= 11
    progress.end(False)


def test_run_scan_finishes_with_done(tmp_path):
    from skillmanager.api import run_scan
    d = tmp_path / 's' / 'a'
    d.mkdir(parents=True)
    (d / 'SKILL.md').write_text('---\nname: a\ndescription: x\n---\n', encoding='utf-8')
    run_scan({'sources': {'t': str(tmp_path / 's')}, 'use_defaults': False})
    assert progress.snapshot()['state'] == 'done'


def test_run_progress_endpoint_function():
    from skillmanager.api import run_progress
    progress.begin('local')
    snap = run_progress({})
    assert snap['state'] == 'running' and snap['stage_count'] == len(progress.ORDER)
    progress.end(False)


def test_eta_is_smoothed_and_pct_never_goes_back():
    t = progress.begin('global')
    progress.stage('scan')
    progress.tick(5, 10)
    first = progress.snapshot()
    t.stage_t0 -= 100          # 突然判断为很慢：原始预计剩余会猛增
    progress.tick(6, 10)
    second = progress.snapshot()
    assert second['pct'] >= first['pct']
    assert second['eta_s'] < first['eta_s'] + 60   # 平滑后不会一下子跳到原始值
    progress.end(False)


def test_units_scale_stage_weight_from_saved_rate():
    t = progress.begin('global')
    progress.stage('security')
    progress.units('security', 1000)
    t.stage_t0 -= 10            # 这一阶段处理 1000 单位用了 10 秒 -> 速率 0.01 秒/单位
    progress.end(True)
    t2 = progress.begin('global')
    progress.stage('security')
    progress.units('security', 3000)
    assert abs(t2.weights['security'] - 30) < 1   # 本次工作量 3 倍 -> 预估 30 秒，而不是沿用上次的 10 秒
    progress.units('security', 0)
    assert t2.weights['security'] == 0.2          # 全部命中缓存：几乎不用时间
    progress.end(False)


def test_security_progress_counts_only_uncached_work(tmp_path):
    from skillmanager import checks
    from skillmanager.scanner import scan_skill_dir
    root = tmp_path / 's'
    for name in ('a', 'b'):
        d = root / name
        d.mkdir(parents=True)
        (d / 'SKILL.md').write_text('---\nname: %s\ndescription: x\n---\n' % name, encoding='utf-8')
    skills = scan_skill_dir(root, 't', {})
    t = progress.begin('local')
    checks.check_security(skills)                 # 冷缓存：两个目录都要真扫
    assert t.units['security'] > 0
    t2 = progress.begin('local')
    checks.check_security(skills)                 # 热缓存：没有要扫的工作量
    assert t2.units['security'] == 0
    progress.end(False)
