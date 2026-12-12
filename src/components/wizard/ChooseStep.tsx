import type { DiffLine, PlanItem, WizardPlan } from '../../domain/plans';
import { actionLabels } from '../../domain/wizard';
import { KIND_TONE } from '../../domain/kinds';
import { useI18n } from '../../i18n/I18nProvider';
import type { UiKey } from '../../i18n/ui';
import { useProgressive } from '../../hooks/useProgressive';
import { cssVars } from '../common/cssVars';
import { MoreButton } from '../common/MoreButton';
import { Rich } from '../common/Rich';
import { DiffView } from './DiffView';

interface Props {
  plan: WizardPlan;
  choices: readonly number[];
  actions: readonly string[];
  lead: string;
  onChoose: (item: number, option: number) => void;
  /** 标为「不是问题」的项（下标） */
  ignored: ReadonlySet<number>;
  onIgnore: (item: number) => void;
}

function previewLines(
  item: PlanItem,
  choice: number,
  actions: readonly string[],
  t: (key: UiKey) => string,
): DiffLine[] {
  if (choice === 1 && item.strip) return item.strip;
  if (choice === 0) return item.diff.length ? item.diff : [{ sign: ' ', text: item.evidence }];
  if (choice === actions.length - 1) return [{ sign: ' ', text: item.locked ? t('w.unsupported') : t('w.nochg') }];
  return [{ sign: '+', text: actions[choice] ?? '' }];
}

/** 第 2 步：每项选一个动作并实时预览 diff。引擎处理不了的项被锁定为「跳过」。 */
export function ChooseStep({ plan, choices, actions, lead, onChoose, ignored, onIgnore }: Props) {
  const { t } = useI18n();
  const last = actions.length - 1;
  const tone = KIND_TONE[plan.kind];
  // 从头截取，前 N 项的下标不变，choices[i] 仍然对得上
  const { shown, rest, more } = useProgressive(plan.items, 30);

  // 批量操作：对所有非锁定项应用指定动作
  const batchChoose = (option: number) => {
    plan.items.forEach((it, i) => {
      if (!it.locked || option === last) {
        onChoose(i, option);
      }
    });
  };

  // 批量切换忽略：所有项统一设为忽略或取消忽略
  const batchIgnore = () => {
    const allIgnored = plan.items.every((_, i) => ignored.has(i));
    plan.items.forEach((_, i) => {
      if (allIgnored && ignored.has(i)) {
        onIgnore(i); // 取消忽略
      } else if (!allIgnored && !ignored.has(i)) {
        onIgnore(i); // 设为忽略
      }
    });
  };

  const allIgnored = plan.items.length > 0 && plan.items.every((_, i) => ignored.has(i));
  return (
    <>
      <Rich as="p" className="wlead" html={lead} />
      <div className="dry">{t('w.dry')}</div>
      <div className={`wbat t-${tone}`}>
        <span className="wbat-label">{t('w.batchAll')}</span>
        <div className="wact">
          <div className="wseg">
            {actions.map((label, j) => (
              <button
                key={label}
                type="button"
                className={`${j === 0 ? 'on' : ''}${j === last ? ' skp' : ''}`.trim()}
                onClick={() => batchChoose(j)}
                title={`${t('w.batchAll')}${label}`}
              >
                {label}
              </button>
            ))}
          </div>
          <button
            type="button"
            className={`wig${allIgnored ? ' on' : ''}`}
            onClick={batchIgnore}
            title={allIgnored ? t('w.batchClearIgnore') : t('w.batchIgnoreAll')}
          >
            {t('w.ign')}
          </button>
        </div>
      </div>
      {shown.map((it, i) => {
        const choice = choices[i] ?? 0;
        const labels = actionLabels(it, actions, (n) => t('w.keepN', { n }));
        const ign = ignored.has(i);
        const lines: DiffLine[] = ign
          ? [{ sign: ' ', text: t('w.ignPrev') }]
          : it.pair && choice < 2
            ? [
                { sign: '-', text: t('w.disN', { n: it.pair.names[choice === 0 ? 1 : 0] }) },
                { sign: ' ', text: labels[choice] ?? '' },
              ]
            : previewLines(it, choice, actions, t);
        return (
          <div className="wi" key={`${i}-${it.skillId}`} style={cssVars({ '--i': i })}>
            <div className="r1">
              <b className="nm">{it.name}</b>
              <div className="wact">
              <div className="wseg">
                {labels.map((label, j) =>
                  it.locked && j !== last ? null : (
                  <button
                    key={label}
                    type="button"
                    disabled={(it.locked && j !== last) || !!it.disabled?.includes(j)}
                    title={it.disabled?.includes(j) ? t('w.optOff') : undefined}
                    className={`${choice === j && !ign ? 'on' : ''}${j === last ? ' skp' : ''}`.trim()}
                    onClick={() => onChoose(i, j)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <button type="button" className={`wig${ign ? ' on' : ''}`} onClick={() => onIgnore(i)}>
                {t('w.ign')}
              </button>
              </div>
            </div>
            <DiffView lines={lines} skillId={it.skillId || undefined} />
          </div>
        );
      })}
      <MoreButton rest={rest} onMore={more} />
    </>
  );
}
