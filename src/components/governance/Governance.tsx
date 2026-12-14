import { useEffect, useMemo, useState } from 'react';
import type { Kind } from '../../domain/kinds';
import type { IgnoredView, KindSummary, SkillView } from '../../domain/model';
import type { WizardPlan } from '../../domain/plans';
import { useI18n } from '../../i18n/I18nProvider';
import { GUIDES, sourceTailLabel } from '../../i18n/guides';
import { cssVars } from '../common/cssVars';
import { ChevronIcon } from '../common/Icons';
import { loadHubPlan } from '../../api/hubPlanCache';
import { useRevealOnOpen } from '../common/useRevealOnOpen';
import { IssueCard, type Affected } from './IssueCard';

/** 每类问题展开后列出的涉及 skill 个数 */
const SAMPLES = 5;

interface Props {
  kinds: KindSummary[];
  active: boolean;
  openKinds: ReadonlySet<Kind>;
  onToggle: (kind: Kind) => void;
  onRun: (kind: Kind) => void;
  /** 多份安装收拢入口 */
  onHub: () => void;
  /** 可收拢候选组数（install_count > 1 的 skill 数），>0 时显示入口卡 */
  hubCount: number;
  plans: Partial<Record<Kind, WizardPlan>>;
  skills: SkillView[];
  onLocate: (id: string) => void;
  /** 标为「不是问题」的条目，最下面列出，可以恢复 */
  ignored: IgnoredView[];
  onRestoreIgnore: (keys: string[]) => void;
}

/** 治理页：按风险排序的问题类别，每类可展开查看处理步骤和涉及的 skill；「多份安装」不是风险，放在最后、默认收起 */
export function Governance({ kinds, active, openKinds, onToggle, onRun, onHub, hubCount, plans, skills, onLocate, ignored, onRestoreIgnore }: Props) {
  const { lang, t } = useI18n();
  const [hubOpen, setHubOpen] = useState(false);
  const [ignOpen, setIgnOpen] = useState(false);
  // 展开后卡片底部在可视区外时，自动往上滚一点，让用户看到内容已经展开
  const hubRef = useRevealOnOpen<HTMLElement>(hubOpen);
  const ignRef = useRevealOnOpen<HTMLElement>(ignOpen);
  const total = kinds.reduce((n, k) => n + k.count, 0);

  // 进入治理页就预热一次收拢候选：引擎侧有短 TTL 缓存，真正点开向导时往往已经命中，
  // 不用再等一轮全量扫描。静默请求，失败也不提示——向导自己会重试并报错。
  useEffect(() => {
    if (active && hubCount > 0) {
      loadHubPlan().catch(() => undefined);
    }
  }, [active, hubCount]);

  // 每类列出前几个涉及的 skill；同名的带上来源目录区分
  const samples = useMemo(() => {
    const byId = new Map(skills.map((s) => [s.id, s] as const));
    const out: Partial<Record<Kind, Affected[]>> = {};
    for (const k of kinds) {
      const picked = (plans[k.kind]?.items ?? []).slice(0, SAMPLES);
      const seen = new Map<string, number>();
      for (const it of picked) seen.set(it.name, (seen.get(it.name) ?? 0) + 1);
      out[k.kind] = picked.map((it) => {
        const src = byId.get(it.skillId)?.source;
        const dup = (seen.get(it.name) ?? 0) > 1 && src;
        return { id: it.skillId, label: dup ? `${it.name} · ${sourceTailLabel(src, lang)}` : it.name };
      });
    }
    return out;
  }, [kinds, plans, skills, lang]);

  return (
    <section className={active ? 'view on' : 'view'} id="v-gov">
      <div className="gov-h">
        <h2>{t('gov.h')}</h2>
        <p>{t('gov.lead', { kinds: kinds.length, n: total })}</p>
        {ignored.length > 0 && <p>{t('gov.ign.lead', { n: ignored.length })}</p>}
      </div>
      {kinds.length === 0 && hubCount === 0 && <div className="empty">{t('gov.empty')}</div>}
      {kinds.map((k, i) => (
        <IssueCard
          key={k.kind}
          kind={k.kind}
          tone={k.tone}
          count={k.count}
          index={i}
          open={openKinds.has(k.kind)}
          affected={samples[k.kind] ?? []}
          more={Math.max(0, k.count - SAMPLES)}
          onToggle={() => onToggle(k.kind)}
          onRun={() => onRun(k.kind)}
          onLocate={onLocate}
        />
      ))}
      {hubCount > 0 && (
        <article ref={hubRef} className={`iss t-lilac${hubOpen ? ' open' : ''}`} id="iss-hub" style={cssVars({ '--i': kinds.length })}>
          <button type="button" className="ih" aria-expanded={hubOpen} onClick={() => setHubOpen((o) => !o)}>
            <span className="in">{hubCount}</span>
            <span className="it">
              <b>{t('hm.card.t')}</b>
              <em>{t('hm.card.d')}</em>
            </span>
            <span className="ch">
              <ChevronIcon />
            </span>
          </button>
          <div className="ib">
            <div className="ibi">
              <div className="pad">
                <div className="cta">
                  <button type="button" className="b-p" onClick={onHub}>
                    {t('hm.h')}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </article>
      )}
      {ignored.length > 0 && (
        <article ref={ignRef} className={`iss t-slate${ignOpen ? ' open' : ''}`} id="iss-ign" style={cssVars({ '--i': kinds.length + 1 })}>
          <button type="button" className="ih" aria-expanded={ignOpen} onClick={() => setIgnOpen((o) => !o)}>
            <span className="in">{ignored.length}</span>
            <span className="it">
              <b>{t('gov.ign.t')}</b>
              <em>{t('gov.ign.d')}</em>
            </span>
            <span className="ch">
              <ChevronIcon />
            </span>
          </button>
          <div className="ib">
            <div className="ibi">
              <div className="pad">
                <ul className="ign">
                  {ignored.map((g) => (
                    <li key={g.key}>
                      <span className="ign-k">{g.kind ? GUIDES[g.kind][lang].title : g.rule}</span>
                      <b>{g.skills.join(' ≈ ')}</b>
                      {g.reason && <em>{g.reason}</em>}
                      <button type="button" className="b-g" onClick={() => onRestoreIgnore([g.key])}>
                        {t('gov.ign.restore')}
                      </button>
                    </li>
                  ))}
                </ul>
                <div className="cta">
                  <button type="button" className="b-p" onClick={() => onRestoreIgnore(ignored.map((g) => g.key))}>
                    {t('gov.ign.all')}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </article>
      )}
    </section>
  );
}
