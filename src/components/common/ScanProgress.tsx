import { useEffect, useState } from 'react';
import { lynxApi } from '../../api/client';
import type { ScanProgressInfo } from '../../api/types';
import { useI18n } from '../../i18n/I18nProvider';

const STAGE_KEYS = {
  scan: 'sp.scan',
  merge: 'sp.merge',
  rules: 'sp.rules',
  dups: 'sp.dups',
  security: 'sp.security',
} as const;
type StageKey = keyof typeof STAGE_KEYS;

/** 扫描进度：真实阶段 + 百分比 + 已用/预计剩余时间。active 为 true 时每 0.5 秒向引擎要一次进度。颜色继承父级，Hero 和空白页都能用。 */
export function ScanProgress({ active }: { active: boolean }) {
  const { t } = useI18n();
  const [snap, setSnap] = useState<ScanProgressInfo | null>(null);

  useEffect(() => {
    if (!active) {
      setSnap(null);
      return;
    }
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const s = await lynxApi.progress();
        if (alive) setSnap(s);
      } catch {
        /* 引擎正忙或刚拉起，下一轮再试 */
      }
      if (alive) timer = setTimeout(poll, 500);
    };
    void poll();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [active]);

  if (!active) return null;

  const live = snap && snap.state === 'running' && snap.stage ? snap : null;
  const pct = live ? Math.round(live.pct * 100) : 0;
  const label = live ? t(STAGE_KEYS[live.stage as StageKey] ?? 'sp.start') : t('sp.start');

  const fmt = (sec: number) => {
    const s = Math.max(1, Math.round(sec));
    return s < 60 ? t('sp.s', { n: s }) : t('sp.ms', { m: Math.floor(s / 60), s: s % 60 });
  };
  const eta = live && live.eta_s != null ? (live.eta_s <= 1.5 ? t('sp.soon') : t('sp.eta', { t: fmt(live.eta_s) })) : '';

  return (
    <div className="sp" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label={label}>
      <div className="sp-top">
        <span className="sp-stage">
          {live ? `${live.stage_index}/${live.stage_count} · ` : ''}
          {label}
        </span>
        <span className="sp-pct">{live ? `${pct}%` : ''}</span>
      </div>
      <div className={`sp-bar${live ? '' : ' ind'}`}>
        <i style={{ width: `${pct}%` }} />
      </div>
      <div className="sp-sub">
        <span>{eta}</span>
        <span>{live ? t('sp.elapsed', { t: fmt(live.elapsed_s) }) : ''}</span>
      </div>
      {live?.first_run && <div className="sp-hint">{t('sp.first')}</div>}
    </div>
  );
}
