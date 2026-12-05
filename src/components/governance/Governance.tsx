import type { Kind } from '../../domain/kinds';
import type { KindSummary } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { useToast } from '../common/Toast';
import { IssueCard } from './IssueCard';

interface Props {
  kinds: KindSummary[];
  active: boolean;
  openKinds: ReadonlySet<Kind>;
  onToggle: (kind: Kind) => void;
  onRun: (kind: Kind) => void;
  /** 重复卡的第二入口：多份安装收拢 */
  onHub: () => void;
}

/** 治理页：按风险排序的问题类别，每类可展开查看处理步骤 */
export function Governance({ kinds, active, openKinds, onToggle, onRun, onHub }: Props) {
  const { t } = useI18n();
  const toast = useToast();

  return (
    <section className={active ? 'view on' : 'view'} id="v-gov">
      <div className="gov-h">
        <h2>{t('gov.h')}</h2>
        <p>{t('gov.lead', { kinds: kinds.length })}</p>
      </div>
      {kinds.length === 0 ? (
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
            onHub={k.kind === 'dup' ? onHub : undefined}
          />
        ))
      )}
    </section>
  );
}
