import { lynxApi } from '../../api/client';
import type { SkillLoc } from '../../domain/plans';
import { useI18n } from '../../i18n/I18nProvider';
import { midEllipsis, shortHome } from '../../utils/path';
import { useToast } from '../common/Toast';

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';

/** 路径前的文件夹图标（描边款）。关系图谱 tooltip 里的打开按钮也用它，两处样式一致 */
export function FolderIcon() {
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

/** 「打开」做在文件夹图标上：路径由引擎按 skill id 自己解析，界面不传路径 */
export function LocOpen({ id }: { id: string }) {
  const { t } = useI18n();
  const toast = useToast();
  return (
    <button
      type="button"
      className="wloc-o"
      title={t('w.openTip')}
      aria-label={t('w.open')}
      onClick={() => {
        lynxApi.openSkill(id).catch(() => toast(t('sk.openFail')));
      }}
    >
      <FolderIcon />
    </button>
  );
}

/** 能打开时图标就是按钮；断开的软链目录不存在，只显示图标 */
function LocIcon({ loc }: { loc: SkillLoc }) {
  return loc.open ? <LocOpen id={loc.id} /> : <FolderIcon />;
}

/** 把路径拆成「所在目录」和「最后一段」：放不下时只省略目录部分，skill 自己的目录名总是完整显示 */
function splitPath(p: string): [string, string] {
  const s = shortHome(p).replace(/[\\/]+$/, '');
  const i = Math.max(s.lastIndexOf('/'), s.lastIndexOf('\\'));
  return i < 0 ? ['', s] : [s.slice(0, i + 1), s.slice(i + 1)];
}

/** 跟在 skill 名称后面、同一行显示的目录位置。宽度不够时中间的目录部分用省略号收起，悬停看完整路径 */
export function LocInline({ loc }: { loc: SkillLoc }) {
  const [head, tail] = splitPath(loc.path);
  return (
    <span className="wloc wloc-in">
      <LocIcon loc={loc} />
      <code className="wloc-p" title={loc.path}>
        {head && <span className="wloc-h">{head}</span>}
        <span className="wloc-t">{tail}</span>
      </code>
    </span>
  );
}

/** 一项涉及多个 skill（功能重复）时，名称下面按 A / B … 列出各自的目录。只有一个时由 LocInline 放在名称后面 */
export function Locs({ locs }: { locs?: SkillLoc[] }) {
  if (!locs || locs.length < 2) return null;
  return (
    <div className="wlocs">
      {locs.map((l, k) => (
        <div className="wloc" key={l.id}>
          <span className="wloc-l">{LETTERS[k] ?? k + 1}</span>
          <LocIcon loc={l} />
          <code className="wloc-p" title={l.path}>
            {midEllipsis(shortHome(l.path), 72)}
          </code>
        </div>
      ))}
    </div>
  );
}
