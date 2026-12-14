import { lynxApi } from '../../api/client';
import type { SkillLoc } from '../../domain/plans';
import { useI18n } from '../../i18n/I18nProvider';
import { midEllipsis, shortHome } from '../../utils/path';
import { useToast } from '../common/Toast';

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';

function FolderIcon() {
  return (
    <svg className="wloc-i" viewBox="0 0 16 16" aria-hidden="true">
      <path
        d="M1.75 4A1.25 1.25 0 0 1 3 2.75h3.05l1.5 1.5H13A1.25 1.25 0 0 1 14.25 5.5v6.5A1.25 1.25 0 0 1 13 13.25H3A1.25 1.25 0 0 1 1.75 12z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.3"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** 「打开」按钮：路径由引擎按 skill id 自己解析，界面不传路径 */
export function LocOpen({ id }: { id: string }) {
  const { t } = useI18n();
  const toast = useToast();
  return (
    <button
      type="button"
      className="wloc-o"
      title={t('w.openTip')}
      onClick={() => {
        lynxApi.openSkill(id).catch(() => toast(t('sk.openFail')));
      }}
    >
      {t('w.open')}
    </button>
  );
}

/** 抽屉里每项下面的目录位置：主目录缩成 ~，太长时中间省略，悬停看完整路径。涉及多份时按 A / B … 标出 */
export function Locs({ locs }: { locs?: SkillLoc[] }) {
  if (!locs?.length) return null;
  const many = locs.length > 1;
  return (
    <div className="wlocs">
      {locs.map((l, k) => (
        <div className="wloc" key={l.id}>
          {many && <span className="wloc-l">{LETTERS[k] ?? k + 1}</span>}
          <FolderIcon />
          <code className="wloc-p" title={l.path}>
            {midEllipsis(shortHome(l.path), 72)}
          </code>
          {l.open && <LocOpen id={l.id} />}
        </div>
      ))}
    </div>
  );
}
