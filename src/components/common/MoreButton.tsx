import { useI18n } from '../../i18n/I18nProvider';

/** 「显示更多」按钮：配合 useProgressive 使用 */
export function MoreButton({ rest, onMore }: { rest: number; onMore: () => void }) {
  const { t } = useI18n();
  if (rest <= 0) return null;
  return (
    <button type="button" className="sk-more" onClick={onMore}>
      {t('inv.more', { n: rest })}
    </button>
  );
}
