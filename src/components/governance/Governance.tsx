import { useEffect } from 'react';
import type { Kind } from '../../domain/kinds';
import type { KindSummary } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { useToast } from '../common/Toast';
import { cssVars } from '../common/cssVars';
import { loadHubPlan } from '../../api/hubPlanCache';
import { IssueCard } from './IssueCard';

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
}

/** 治理页：按风险排序的问题类别，每类可展开查看处理步骤；顶部是独立的「重复安装」收拢入口 */
export function Governance({ kinds, active, openKinds, onToggle, onRun, onHub, hubCount }: Props) {
  const { t } = useI18n();
  const toast = useToast();

  // 进入治理页就预热一次收拢候选：引擎侧有短 TTL 缓存，真正点开向导时往往已经命中，
  // 不用再等一轮全量扫描（实测单次扫描要 10+ 秒）。静默请求，失败也不提示——向导自己会重试并报错。
  useEffect(() => {
    if (active && hubCount > 0) {
      loadHubPlan().catch(() => undefined);
    }
  }, [active, hubCount]);

  return (
    <section className={active ? 'view on' : 'view'} id="v-gov">
      <div className="gov-h">
        <h2>{t('gov.h')}</h2>
        <p>{t('gov.lead', { kinds: kinds.length })}</p>
      </div>
      {hubCount > 0 && (
        <article className="iss t-lilac open" id="iss-hub" style={cssVars({ '--i': 0 })}>
          <div className="ih">
            <span className="in">{hubCount}</span>
            <span className="it">
              <b>{t('hm.card.t')}</b>
              <em>{t('hm.card.d')}</em>
            </span>
          </div>
          <div className="ib">
            <div className="ibi">
              <div className="pad">
                <p className="wlead">{t('hm.card.lead')}</p>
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
      {kinds.length === 0 && hubCount === 0 ? (
        <div className="empty">{t('gov.empty')}</div>
      ) : (
        kinds.map((k, i) => (
          <IssueCard
            key={k.kind}
            kind={k.kind}
            tone={k.tone}
            count={k.count}
            index={i}
            open={openKinds.has(k.kind)}
            onToggle={() => onToggle(k.kind)}
            onRun={() => onRun(k.kind)}
            onLater={() => toast(t('later.t'))}
          />
        ))
      )}
    </section>
  );
}
