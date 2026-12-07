import { useEffect, useRef } from 'react';
import type { SkillView } from '../../domain/model';
import { useEntered } from '../../hooks/useEntered';
import { useProgressive } from '../../hooks/useProgressive';
import { MoreButton } from '../common/MoreButton';
import { useI18n } from '../../i18n/I18nProvider';
import { CloseIcon } from '../common/Icons';
import { absTime, relTime } from '../../utils/reltime';

interface Props {
  skill: SkillView;
  onClose: () => void;
}

/** 调用记录详情面板：一个 skill 历史被调用的情况，按时间倒序。 */
export function UsagePanel({ skill, onClose }: Props) {
  const { lang, t } = useI18n();
  const entered = useEntered();
  const panel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    panel.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const usage = skill.usage;
  const history = usage?.history ?? [];
  const { shown, rest, more } = useProgressive(history, 50);
  const last = usage?.last_at ? relTime(usage.last_at, lang) : null;

  return (
    <>
      <div className={entered ? 'scrim on' : 'scrim'} onClick={onClose} />
      <div ref={panel} className={`wiz um${entered ? ' on' : ''}`} role="dialog" aria-modal="true" aria-labelledby="umT" tabIndex={-1}>
        <header className="wh">
          <div>
            <h3 id="umT">{skill.name}</h3>
            <p>
              {usage ? t('usage.calls', { n: usage.count }) : t('usage.none')}
              {last ? ` · ${t('usage.last', { t: last })}` : ''}
            </p>
          </div>
          <button type="button" className="wx" aria-label={t('usage.close')} onClick={onClose}>
            <CloseIcon />
          </button>
        </header>
        <p className="um-sub">{t('usage.sub')}</p>
        {history.length === 0 ? (
          <div className="um-empty">{t('usage.none')}</div>
        ) : (
          <ol className="um-list">
            {shown.map((ev, i) => (
              <li key={i}>
                <span className="um-dot" />
                <div className="um-row">
                  <time>{absTime(ev.at, lang)}</time>
                  <span className="um-meta">
                    {ev.project && <em>{ev.project}</em>}
                    {ev.entrypoint && <em className="um-ep">{ev.entrypoint}</em>}
                  </span>
                </div>
              </li>
            ))}
            {rest > 0 && (
              <li className="um-more">
                <MoreButton rest={rest} onMore={more} />
              </li>
            )}
          </ol>
        )}
      </div>
    </>
  );
}
