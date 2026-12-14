import { useI18n } from '../../i18n/I18nProvider';
import { CloseIcon } from '../common/Icons';

interface Props {
  /** null 表示数据还在加载，顶部显示省略号而不是误导性的 0 */
  count: number | null;
  title: string;
  desc: string;
  onClose: () => void;
  /** 标题的 id，对话框用 aria-labelledby 指向它；不同抽屉各自传，避免指向不存在的 id */
  titleId?: string;
}

export function WizardHeader({ count, title, desc, onClose, titleId = 'wizT' }: Props) {
  const { t } = useI18n();
  return (
    <header className="wh">
      <span className="wd">{count === null ? '…' : count}</span>
      <div>
        <h3 id={titleId}>{title}</h3>
        <p>{desc}</p>
      </div>
      <button type="button" className="wx" aria-label={t('w.close')} onClick={onClose}>
        <CloseIcon />
      </button>
    </header>
  );
}
