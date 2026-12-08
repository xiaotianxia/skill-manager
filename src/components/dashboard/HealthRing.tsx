import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { CSSProperties, MouseEvent as ReactMouseEvent, ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { TREND_MAX_POINTS, TREND_MIN_GOV, dayKey, type Breakdown, type HealthTrend, type TrendEvent } from '../../domain/health';
import { KINDS, KIND_TONE, type Kind } from '../../domain/kinds';
import type { HealthLevel } from '../../domain/model';
import { GUIDES } from '../../i18n/guides';
import { useI18n } from '../../i18n/I18nProvider';
import { CountUp } from '../common/CountUp';
import { cssVars } from '../common/cssVars';

const TICKS = 60;
const STEP = (2 * Math.PI) / TICKS;
/** 环外差值弧的半径（刻度外沿是 114） */
const ARC_R = 123;
/** 趋势线的 viewBox；实际按卡片宽度拉伸，线和点用 non-scaling-stroke 保持粗细 */
const SW = 200;
const SH = 20;
const EVENT_TONE: Record<TrendEvent, string> = { fix: 'mint', hub: 'lilac', restore: 'slate' };
const EN_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const angle = (i: number) => i * STEP - Math.PI / 2;
const polar = (a: number, r: number): [string, string] => [
  (120 + Math.cos(a) * r).toFixed(1),
  (120 + Math.sin(a) * r).toFixed(1),
];
const signed = (n: number) => (n > 0 ? `+${n}` : n < 0 ? `\u2212${-n}` : '\u00b10');

interface Props {
  health: number;
  level: HealthLevel;
  active: boolean;
  breakdown: Breakdown;
  trend: HealthTrend | null;
}

interface TipState {
  x: number;
  y: number;
  body: ReactNode;
}

/**
 * 60 根刻度组成的健康环：按分数依次点亮，颜色从蓝渐变到青。
 * 有上一次记录时，环外用一段弧标出这次涨跌了几格，徽章旁显示环比；记录满 3 天再加一行趋势线。
 * 卡片高度不变：趋势行出现时，环让出这一行的高度（见 app.css 的 .health.trend）。
 */
export function HealthRing({ health, level, active, breakdown, trend }: Props) {
  const { t, lang } = useI18n();
  const [lit, setLit] = useState(0);
  const [tip, setTip] = useState<TipState | null>(null);
  const tipRef = useRef<HTMLDivElement>(null);

  const ticks = useMemo(
    () =>
      Array.from({ length: TICKS }, (_, i) => {
        const a = angle(i);
        const big = i % 5 === 0;
        const [x1, y1] = polar(a, 92);
        const [x2, y2] = polar(a, big ? 114 : 107);
        return { i, big, x1, y1, x2, y2 };
      }),
    [],
  );

  // 每次切回大盘、或分数变化都从 0 重新点亮
  useEffect(() => {
    setLit(0);
    if (!active) return;
    const frame = requestAnimationFrame(() => setLit(Math.round((health / 100) * TICKS)));
    return () => cancelAnimationFrame(frame);
  }, [health, active]);

  useEffect(() => {
    if (!active) setTip(null);
  }, [active]);

  // 悬浮提示挂在 body 上，靠近右 / 下边缘时翻到鼠标另一侧
  useLayoutEffect(() => {
    const el = tipRef.current;
    if (!el || !tip) return;
    const r = el.getBoundingClientRect();
    let x = tip.x + 14;
    let y = tip.y + 16;
    if (x + r.width > window.innerWidth - 8) x = tip.x - r.width - 14;
    if (y + r.height > window.innerHeight - 8) y = tip.y - r.height - 12;
    el.style.left = `${Math.max(8, x)}px`;
    el.style.top = `${Math.max(8, y)}px`;
  }, [tip]);

  const show = (e: ReactMouseEvent, body: ReactNode) => {
    e.stopPropagation();
    setTip({ x: e.clientX, y: e.clientY, body });
  };
  const hide = () => setTip(null);

  const now = new Date();
  const today = dayKey(now);
  const yd = new Date(now);
  yd.setDate(yd.getDate() - 1);
  const yesterday = dayKey(yd);
  const fmtTime = (at: string) => {
    const d = new Date(at);
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  };
  const fmtDay = (day: string) => {
    const [, m, d] = day.split('-').map(Number);
    return lang === 'zh' ? `${m}月${d}日` : `${EN_MONTHS[m - 1]} ${d}`;
  };
  const nameDay = (day: string) => (day === today ? t('ring.today') : day === yesterday ? t('ring.yday') : fmtDay(day));
  const title = (k: Kind) => GUIDES[k][lang].title;
  const swatch = (tone: string) => <i className="hr-sw" style={{ background: `var(--${tone})` }} />;

  const prev = trend?.prev ?? null;
  // 和治理前那次扫描比时写「上次」，和前几天比时写日期
  const prevName = prev ? (prev.basis === 'gov' ? t('ring.gov') : nameDay(prev.day)) : '';
  const prevFoot = prev
    ? prev.basis === 'gov'
      ? t('ring.d.foot.gov', { date: nameDay(prev.day), time: fmtTime(prev.at) })
      : t('ring.d.foot', { date: fmtDay(prev.day) })
    : '';
  const prevScore = prev ? prev.breakdown.health : null;
  const delta = prevScore === null ? 0 : health - prevScore;
  const tone = prevScore === null ? null : trend?.ruleChanged ? 'rule' : delta > 0 ? 'up' : delta < 0 ? 'dn' : 'eq';
  const target = Math.round((health / 100) * TICKS);
  const prevTicks = prevScore === null ? null : Math.round((prevScore / 100) * TICKS);
  // 环点亮完之后，差值弧和上次的位置再淡入
  const settle = `${target * 18 + 350}ms`;
  // 满 2 次治理才显示趋势；按次数画，每条记录一个点（最多近 20 次）
  const points = trend && trend.govCount >= TREND_MIN_GOV && trend.points.length >= 2 ? trend.points : null;

  const ringTip = (
    <>
      <div className="hr-th">{t('ring.bd.h')}</div>
      {breakdown.deductions.length === 0 ? (
        <div>{t('ring.bd.none')}</div>
      ) : (
        breakdown.deductions.map((d) => (
          <div className="hr-tr" key={d.kind}>
            <div>
              {swatch(KIND_TONE[d.kind])}
              {title(d.kind)}
              <small>{t('ring.bd.n', { n: d.skills })}</small>
            </div>
            <em>{`\u2212${d.points || '<1'}`}</em>
          </div>
        ))
      )}
    </>
  );

  const deltaTip = (() => {
    if (!prev) return null;
    const before = new Map(prev.breakdown.deductions.map((d) => [d.kind, d]));
    const after = new Map(breakdown.deductions.map((d) => [d.kind, d]));
    const rows = KINDS.flatMap((k) => {
      const a = before.get(k);
      const b = after.get(k);
      const gain = (a?.points ?? 0) - (b?.points ?? 0);
      if (!gain && (a?.skills ?? 0) === (b?.skills ?? 0)) return [];
      return [
        <div className="hr-tr" key={k}>
          <div>
            {swatch(KIND_TONE[k])}
            {t('ring.d.kind', { title: title(k), a: a?.skills ?? 0, b: b?.skills ?? 0 })}
          </div>
          <em>{signed(gain)}</em>
        </div>,
      ];
    });
    const totalChanged = prev.breakdown.total !== breakdown.total;
    return (
      <>
        <div className="hr-th">{t('ring.d.h', { date: prevName, a: prev.breakdown.health, b: health })}</div>
        {rows}
        {totalChanged && (
          <div className="hr-tr">
            <div>{t('ring.d.total', { a: prev.breakdown.total, b: breakdown.total })}</div>
          </div>
        )}
        {rows.length === 0 && !totalChanged && <div>{t('ring.d.none')}</div>}
        {trend?.ruleChanged && <div className="hr-note">{t('ring.d.rule')}</div>}
        <div className="hr-tf">{prevFoot}</div>
      </>
    );
  })();

  const pointTip = (list: NonNullable<typeof points>, i: number) => {
    const p = list[i];
    return (
      <>
        <div className="hr-th">{t('ring.pt', { date: `${nameDay(p.day)} ${fmtTime(p.at)}`, n: p.score })}</div>
        {p.events.map((e) => (
          <div key={e}>
            {swatch(EVENT_TONE[e])}
            {t(`ring.ev.${e}`)}
          </div>
        ))}
        {p.rule && (
          <div>
            <i className="hr-sw rl" />
            {t('ring.ev.rule')}
          </div>
        )}
        {i > 0 && <div className="hr-tf">{t('ring.pt.d', { d: signed(p.score - list[i - 1].score) })}</div>}
      </>
    );
  };

  const arc = (() => {
    if (prevTicks === null || prevTicks === target || !prev) return null;
    const lo = Math.min(prevTicks, target);
    const hi = Math.max(prevTicks, target);
    const a0 = angle(lo) - STEP / 2;
    const a1 = angle(hi) - STEP / 2;
    const [sx, sy] = polar(a0, ARC_R);
    const [ex, ey] = polar(a1, ARC_R);
    const [mx, my] = polar(angle(prevTicks) - STEP / 2, ARC_R);
    const arcTone = tone === 'up' ? 'mint' : tone === 'dn' ? 'coral' : 'slate';
    return (
      <g
        className={`hr-arc t-${arcTone}${lit > 0 ? ' on' : ''}${tone === 'rule' ? ' dash' : ''}`}
        style={{ ['--hd' as string]: settle } as CSSProperties}
        onClick={(e) => e.stopPropagation()}
        onMouseMove={(e) =>
          show(
            e,
            <>
              <div className="hr-th">{t('ring.pt', { date: prevName, n: prev.breakdown.health })}</div>
              <div className="hr-tf">{prevFoot}</div>
            </>,
          )
        }
      >
        <path d={`M${sx},${sy} A${ARC_R},${ARC_R} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${ex},${ey}`} />
        <path className="hr-arc-hit" d={`M${sx},${sy} A${ARC_R},${ARC_R} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${ex},${ey}`} />
        {/* 小圆点在屏幕上只有两三个像素，用一个透明的大圆接住鼠标 */}
        <circle className="hr-hit" cx={mx} cy={my} r={14} />
        <circle className="hr-pm" cx={mx} cy={my} r={4.5} />
      </g>
    );
  })();

  // 趋势行：刻度柱。固定 TREND_MAX_POINTS 个槽位，最新一次在最右，空槽位留浅色刻度；
  // 柱色同刻度环的蓝→青渐变，治理那次柱顶加彩色短横，规则更新在那一次前画竖虚线
  const trendRow = (() => {
    if (!points) return null;
    const n = points.length;
    const vals = points.map((p) => p.score);
    const mn = Math.min(...vals);
    const mx = Math.max(...vals);
    // 纵轴至少覆盖 4 分：1 分的变化看得出起伏，又不会被放大成悬崖
    const span = Math.max(mx - mn, 4);
    const lo = (mn + mx) / 2 - span / 2 - 0.5;
    const hi = lo + span + 1;
    const step = (SW - 4) / TREND_MAX_POINTS;
    const X = (i: number) => SW - 2 - step / 2 - (n - 1 - i) * step;
    const top = (v: number) => Math.min(SH - 5, SH - 5 - ((v - lo) / (hi - lo)) * (SH - 9));
    const tone = (f: number) => `rgb(${Math.round(47 - 47 * f)},${Math.round(107 + 87 * f)},255)`;
    const change = vals[n - 1] - vals[0];
    const onMove = (e: ReactMouseEvent<SVGSVGElement>) => {
      const r = e.currentTarget.getBoundingClientRect();
      const x = ((e.clientX - r.left) / r.width) * SW;
      const i = n - 1 - Math.round((X(n - 1) - x) / step);
      if (i < 0 || i >= n) hide();
      else show(e, pointTip(points, i));
    };
    return (
      <div className="hr-trend">
        <em>{t('ring.runs', { n })}</em>
        <svg viewBox={`0 0 ${SW} ${SH}`} preserveAspectRatio="none" onMouseMove={onMove} onMouseLeave={hide}>
          <line className="hr-base" x1={0} x2={SW} y1={SH - 0.5} y2={SH - 0.5} />
          {Array.from({ length: Math.max(0, TREND_MAX_POINTS - n) }, (_, k) => {
            const x = (2 + step / 2 + k * step).toFixed(1);
            return <line key={`s${k}`} className="hr-slot" x1={x} x2={x} y1={SH - 3} y2={SH} />;
          })}
          {points.map((p, i) => {
            const x = X(i);
            const y = top(p.score);
            const ev = p.events[p.events.length - 1];
            return (
              <g key={`${p.at}-${i}`}>
                {p.rule && <line className="hr-rule" x1={x - step / 2} x2={x - step / 2} y1={0} y2={SH} />}
                <line
                  className={`hr-bar${i === n - 1 ? ' last' : ''}`}
                  x1={x}
                  x2={x}
                  y1={SH}
                  y2={y}
                  style={{ stroke: tone(n > 1 ? i / (n - 1) : 1) }}
                />
                {ev && <line className={`hr-ev t-${EVENT_TONE[ev]}`} x1={x - 3.5} x2={x + 3.5} y1={y - 2.5} y2={y - 2.5} />}
              </g>
            );
          })}
        </svg>
        <b className={change > 0 ? 'up' : change < 0 ? 'dn' : 'eq'}>{signed(change)}</b>
      </div>
    );
  })();

  /** 鼠标是否在刻度环以内（含刻度）：环外的差值弧、小圆点和方框四角不显示扣分构成 */
  const inDial = (el: Element, x: number, y: number) => {
    const r = el.getBoundingClientRect();
    const k = 240 / r.width;
    return Math.hypot((x - r.left) * k - 120, (y - r.top) * k - 120) <= 116;
  };


  return (
    <div className={`c health${points ? ' trend' : ''} span4`} style={cssVars({ '--d': 1 })}>
      <div
        className="ringbox"
        onMouseMove={(e) => {
          // 只在刻度环以内显示扣分构成；圆盘不可点击
          if (inDial(e.currentTarget, e.clientX, e.clientY)) show(e, ringTip);
          else hide();
        }}
        onMouseLeave={hide}
      >
        <svg id="ring" viewBox="0 0 240 240">
          {ticks.map((k) => {
            let style: CSSProperties | undefined;
            if (k.i < lit) {
              const f = lit > 1 ? k.i / (lit - 1) : 0;
              style = {
                transition: `stroke .35s ${k.i * 18}ms`,
                stroke: `rgb(${Math.round(47 - 47 * f)},${Math.round(107 + 87 * f)},255)`,
              };
            } else if (lit > 0 && prevTicks !== null && k.i < prevTicks) {
              // 比上次少亮的那几格：淡红（规则更新时淡灰）
              style = {
                transition: `stroke .35s ${settle}, opacity .35s ${settle}`,
                stroke: `var(--${tone === 'rule' ? 'slate' : 'coral'})`,
                opacity: 0.35,
              };
            }
            return (
              <line
                key={k.i}
                x1={k.x1}
                y1={k.y1}
                x2={k.x2}
                y2={k.y2}
                strokeWidth={k.big ? 5 : 4}
                strokeLinecap="round"
                style={style}
              />
            );
          })}
          {arc}
        </svg>
        <div className="rc">
          <b>
            <CountUp value={health} active={active} />
          </b>
          <span>{t('ring.l')}</span>
        </div>
      </div>
      <div className="hr-row">
        <span className="badge">{t(`badge.${level}`)}</span>
        {prev && deltaTip && (
          <span className={`hr-dl ${tone}`} onMouseMove={(e) => show(e, deltaTip)} onMouseLeave={hide}>
            {delta > 0 ? '\u2191' : delta < 0 ? '\u2193' : '\u00b1'} {Math.abs(delta)}
            <small>
              {trend?.ruleChanged
                ? t('ring.vs.rule')
                : prev.basis === 'gov'
                  ? t('ring.vs.gov')
                  : prev.day === yesterday
                  ? t('ring.vs.yday')
                  : t('ring.vs.date', { date: fmtDay(prev.day) })}
            </small>
          </span>
        )}
      </div>
      {trendRow}
      {tip &&
        createPortal(
          <div ref={tipRef} role="tooltip" className="tip on sk-tip is-hint hr-tip">
            {tip.body}
          </div>,
          document.body,
        )}
    </div>
  );
}
