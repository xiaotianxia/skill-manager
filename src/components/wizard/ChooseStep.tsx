import type { DiffLine, PlanItem, WizardPlan } from '../../domain/plans';
import { KIND_TONE } from '../../domain/kinds';
import { useI18n } from '../../i18n/I18nProvider';
import type { UiKey } from '../../i18n/ui';
import { useProgressive } from '../../hooks/useProgressive';
import { cssVars } from '../common/cssVars';
import { MoreButton } from '../common/MoreButton';
import { Rich } from '../common/Rich';
import { DiffView } from './DiffView';
import { LocInline, LocOpen, Locs } from './Locs';
import { shortHome } from '../../utils/path';
import { evidenceText } from './evidence';

interface Props {
  plan: WizardPlan;
  choices: readonly number[];
  actions: readonly string[];
  lead: string;
  onChoose: (item: number, option: number) => void;
  /** 标为「不是问题」的项（下标） */
  ignored: ReadonlySet<number>;
  onIgnore: (item: number) => void;
  /** 同名组每项保留哪份（下标） */
  keeps: readonly number[];
  /** 点选同名组里要保留的那份（同时切到「保留一份」） */
  onKeep: (item: number, k: number) => void;
  /** 批量：一次设好多项，避免逐项更新在大列表下变成 O(N²) */
  onChooseMany: (items: number[], option: number) => void;
  onIgnoreMany: (items: number[], on: boolean) => void;
}

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';

function previewLines(
  item: PlanItem,
  choice: number,
  actions: readonly string[],
  t: (key: UiKey, vars?: Record<string, string | number>) => string,
): DiffLine[] {
  if (choice === 1 && item.strip) return item.strip;
  if (choice === 0) return item.diff.length ? item.diff : [{ sign: ' ', text: evidenceText(item, t) }];
  if (choice === actions.length - 1) return [{ sign: ' ', text: item.locked ? t('w.unsupported') : t('w.nochg') }];
  return [{ sign: '+', text: actions[choice] ?? '' }];
}

/** 这一项能否选动作 j：锁定项只能「跳过」，disabled 里的动作不可选 */
function canPick(item: PlanItem, j: number, last: number): boolean {
  if (item.locked) return j === last;
  return !item.disabled?.includes(j);
}

/**
 * 第 2 步：每项选一个动作并实时预览 diff。
 * 上下两排按钮共用同一组文案（基础动作名）、同一套类名；锁定项的按钮显示为禁用而不是隐藏，
 * 按钮数量和位置因此上下一致。重复组的具体版本/路径放到下方预览区，不塞进按钮。
 */
export function ChooseStep({ plan, choices, actions, lead, onChoose, ignored, onIgnore, keeps, onKeep, onChooseMany, onIgnoreMany }: Props) {
  const { t } = useI18n();
  const last = actions.length - 1;
  const tone = KIND_TONE[plan.kind];
  // 从头截取，前 N 项的下标不变，choices[i] 仍然对得上
  const { shown, rest, more } = useProgressive(plan.items, 30);
  const pick = (i: number) => choices[i] ?? 0;

  // 批量操作：只对能选这个动作的项生效
  const batchChoose = (option: number) => {
    onChooseMany(plan.items.flatMap((it, i) => (canPick(it, option, last) ? [i] : [])), option);
  };

  // 批量切换忽略：所有项统一设为忽略或取消忽略
  const batchIgnore = () => {
    const all = plan.items.every((_, i) => ignored.has(i));
    onIgnoreMany(plan.items.map((_, i) => i), !all);
  };

  // 批量行的选中态反映整体：未忽略的可操作项都选了同一个动作时，高亮那个动作
  const active = plan.items.map((it, i) => ({ it, i })).filter(({ i }) => !ignored.has(i));
  const open = active.filter(({ it }) => !it.locked);
  const pool = open.length ? open : active;
  const first = pool.length ? pick(pool[0].i) : -1;
  const batchChoice = pool.length && pool.every(({ i }) => pick(i) === first) ? first : null;
  const allIgnored = plan.items.length > 0 && active.length === 0;
  const mixed =
    plan.items.length > 0 && !allIgnored && (batchChoice === null || active.length < plan.items.length);
  // 列出各动作的项数：统一时显示「禁用 N」，混合时显示「混合 · 禁用 5 / 隔离 2」
  const ignN = plan.items.length - active.length;
  const dist = [
    ...actions
      .map((label, j) => ({ label, n: pool.filter(({ i }) => pick(i) === j).length }))
      .filter((d) => d.n > 0)
      .map((d) => `${d.label} ${d.n}`),
    ...(ignN ? [`${t('w.ign')} ${ignN}`] : []),
  ].join(' / ');

  const pairLines = (it: PlanItem, choice: number): DiffLine[] | null => {
    if (!it.pair) return null;
    const [a, b] = it.pair.names;
    if (choice === 0)
      return [
        { sign: '+', text: `A  ${t('w.keepN', { n: a })}` },
        { sign: '-', text: `B  ${t('w.disN', { n: b })}` },
      ];
    if (choice === 1)
      return [
        { sign: '-', text: `A  ${t('w.disN', { n: a })}` },
        { sign: '+', text: `B  ${t('w.keepN', { n: b })}` },
      ];
    return [
      { sign: ' ', text: `A  ${a}` },
      { sign: ' ', text: `B  ${b}` },
    ];
  };

  return (
    <>
      <Rich as="p" className="wlead" html={lead} />
      <div className="dry">{t('w.dry')}</div>
      <div className={`wbat t-${tone}`}>
        <span className="wbat-label">
          {t('w.batchAll')}
          {dist && (
            <i className="wbat-mix">
              {' · '}
              {mixed ? `${t('w.batchMixed')} · ` : ''}
              {dist}
            </i>
          )}
        </span>
        <div className="wact">
          <div className="wseg">
            {actions.map((label, j) => (
              <button
                key={label}
                type="button"
                disabled={!plan.items.some((it) => canPick(it, j, last))}
                className={`${batchChoice === j && !allIgnored ? 'on' : ''}${j === last ? ' skp' : ''}`.trim()}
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
        const choice = pick(i);
        const ign = ignored.has(i);
        const lines: DiffLine[] = ign
          ? [{ sign: ' ', text: t('w.ignPrev') }]
          : (pairLines(it, choice) ?? previewLines(it, choice, actions, t));
        const g = it.locked || ign ? undefined : it.group;
        return (
          <div className="wi" key={`${i}-${it.skillId}`} style={cssVars({ '--i': i })}>
            <div className="r1">
              <div className="wi-h">
                <b className="nm" title={it.name}>
                  {it.name}
                </b>
                {/* 同名组的目录放在下面每一份里，这里不重复 */}
                {!g && it.locs?.length === 1 && <LocInline loc={it.locs[0]} />}
              </div>
              <div className="wact">
                <div className="wseg">
                  {actions.map((label, j) => (
                    <button
                      key={label}
                      type="button"
                      disabled={!canPick(it, j, last)}
                      title={it.disabled?.includes(j) ? t('w.optOff') : it.locked && j !== last ? t('w.unsupported') : undefined}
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
            {!g && <Locs locs={it.locs} />}
            {(() => {
              if (!g) return <DiffView lines={lines} skillId={it.skillId || undefined} />;
              // 同名组：列出各份，点选要保留的那份；选「保留一份」时保留的标 +，其余标 -
              const one = choice === 0;
              const kept = keeps[i] ?? g.rec ?? 0;
              return (
                <div className="diff wkeep" role="radiogroup" aria-label={t('w.pickKeep')}>
                  {g.names.map((n, k) => {
                    const on = one && k === kept;
                    const loc = it.locs?.find((l) => l.id === g.ids[k]);
                    return (
                      <div key={g.ids[k]} className={`wk-row ${one ? (on ? 'p' : 'm') : 'o'}`}>
                        <button
                          type="button"
                          role="radio"
                          aria-checked={on}
                          className="wk-pick"
                          title={t('w.pickKeep')}
                          onClick={() => onKeep(i, k)}
                        >
                          <span className="wk-s">{one ? (on ? '+' : '-') : '\u00a0'}</span>
                          <span className="wk-l">{LETTERS[k] ?? k + 1}</span>
                          <span className="wk-n">
                            <span>{n}</span>
                            {loc && (
                              <small className="wk-p" title={loc.path}>
                                {shortHome(loc.path)}
                              </small>
                            )}
                          </span>
                          {g.rec === k && <em className="wk-rec">{t('w.recTag')}</em>}
                          {one && <em>{on ? t('w.keepTag') : t('w.dropTag')}</em>}
                        </button>
                        {loc?.open && <LocOpen id={loc.id} />}
                      </div>
                    );
                  })}
                </div>
              );
            })()}
          </div>
        );
      })}
      <MoreButton rest={rest} onMore={more} />
    </>
  );
}
