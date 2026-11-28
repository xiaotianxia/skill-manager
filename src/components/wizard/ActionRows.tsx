import { useI18n } from '../../i18n/I18nProvider';
import { CheckIcon } from '../common/Icons';

export type RowState = '' | 'skipd' | 'ok' | 'run';

export interface Row {
  id: string;
  name: string;
  action: string;
  state: RowState;
}

/** 确认页和执行页共用的清单：每个 skill 对应哪个动作、是否被跳过 */
export function ActionRows({ rows }: { rows: Row[] }) {
  const { t } = useI18n();
  return (
    <>
      {rows.map((r) => (
        <div key={r.id} className={`wrow ${r.state}`.trim()}>
          <span className="ic">{r.state === 'ok' ? <CheckIcon /> : null}</span>
          <span className="nm">{r.name}</span>
          <span className="ac">{r.state === 'skipd' ? t('w.skip') : r.action}</span>
        </div>
      ))}
    </>
  );
}
