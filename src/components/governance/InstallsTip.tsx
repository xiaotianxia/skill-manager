import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { lynxApi } from '../../api/client';
import type { HubGroup } from '../../api/types';
import { useI18n } from '../../i18n/I18nProvider';
import { sourceLabel } from '../../i18n/guides';
import { useToast } from '../common/Toast';
import { errorText } from '../../utils/errorText';
import { FolderIcon } from '../common/Icons';

const GAP = 6;
const MARGIN = 8;
const SHOW_DELAY = 180;
/** 从名字移到提示上要穿过一条缝：稍等再收，鼠标才够得着里面的按钮 */
const HIDE_DELAY = 160;

/** 家目录换成 ~ */
export const tildify = (p: string) => p.replace(/^(?:\/(?:Users|home)\/[^/]+|[A-Za-z]:\\Users\\[^\\]+)(?=[/\\]|$)/, '~');

/** 收拢向导里每组的名字：悬停显示这个 skill 装在哪些位置，每处前面的文件夹按钮能在文件管理器里打开。
 * 和 OpenAt 一样挂在 body 下、用应用统一的深色提示，但它能点，所以鼠标移进去不会收起。 */
export function InstallsTip({ group, children }: { group: HubGroup; children: ReactNode }) {
  const { lang, t } = useI18n();
  const toast = useToast();
  const [rect, setRect] = useState<DOMRect | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const timer = useRef<number | undefined>(undefined);

  const later = (fn: () => void, ms: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(fn, ms);
  };
  const show = (el: HTMLElement) => {
    const r = el.getBoundingClientRect();
    later(() => setRect(r), SHOW_DELAY);
  };
  const hide = () => later(() => setRect(null), HIDE_DELAY);
  const keep = () => window.clearTimeout(timer.current);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  // 列表滚动后位置对不上，直接收起；提示自己里面滚动不算
  useEffect(() => {
    if (!rect) return;
    const onScroll = (e: Event) => {
      if (tipRef.current?.contains(e.target as Node)) return;
      window.clearTimeout(timer.current);
      setRect(null);
    };
    window.addEventListener('scroll', onScroll, true);
    return () => window.removeEventListener('scroll', onScroll, true);
  }, [rect]);

  // 默认在名字下方左对齐，放不下翻到上方，左右不出屏
  useLayoutEffect(() => {
    const el = tipRef.current;
    if (!rect || !el) return;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    const left = Math.min(Math.max(rect.left, MARGIN), window.innerWidth - w - MARGIN);
    const below = rect.bottom + GAP;
    el.style.left = `${left}px`;
    el.style.top = `${below + h <= window.innerHeight - MARGIN ? below : Math.max(MARGIN, rect.top - h - GAP)}px`;
  }, [rect]);

  const open = (path: string) => {
    if (busy) return;
    setBusy(path);
    lynxApi
      .hubOpen(path)
      .catch((err) => toast(t('hm.tip.fail', { why: errorText(err, t) })))
      .finally(() => setBusy(null));
  };

  const rows = group.writable;

  return (
    <>
      <span className="hm-gi" onMouseEnter={(e) => show(e.currentTarget)} onMouseLeave={hide}>
        {children}
      </span>
      {rect &&
        createPortal(
          <div
            ref={tipRef}
            role="tooltip"
            className="tip on sk-tip hm-tip"
            onMouseEnter={keep}
            onMouseLeave={hide}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="tn">{t('hm.tip.h', { n: rows.length })}</div>
            <ul>
              {rows.map((i) => (
                <li key={`${i.id}|${i.path}`}>
                  <button
                    type="button"
                    className="hm-tip-o"
                    title={t('hm.tip.open')}
                    aria-label={`${t('hm.tip.open')}: ${i.path}`}
                    disabled={busy === i.path}
                    onClick={() => open(i.path)}
                  >
                    <FolderIcon />
                  </button>
                  <code className="hm-tip-p" title={i.path}>
                    {/* 只在 / 后面换行，不把目录名从中间劈开 */}
                    {tildify(i.path)
                      .split('/')
                      .map((seg, k, all) => (
                        <span key={k}>
                          {seg}
                          {k < all.length - 1 && (
                            <>
                              /<wbr />
                            </>
                          )}
                        </span>
                      ))}
                  </code>
                  <div className="hm-tip-m">
                    {i.agent && <em>{sourceLabel(i.agent, lang)}</em>}
                    {i.path === group.canonical && <em className="k">{t('hm.tip.canon')}</em>}
                  </div>
                </li>
              ))}
            </ul>
          </div>,
          document.body,
        )}
    </>
  );
}
