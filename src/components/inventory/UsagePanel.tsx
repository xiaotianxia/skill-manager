import { useRef } from 'react';
import { useDialog } from '../../hooks/useDialog';
import type { SkillView } from '../../domain/model';
import { useEntered } from '../../hooks/useEntered';
import { useProgressive } from '../../hooks/useProgressive';
import { MoreButton } from '../common/MoreButton';
import { useI18n } from '../../i18n/I18nProvider';
import { CloseIcon } from '../common/Icons';
import { absTime, relTime } from '../../utils/reltime';
import { lynxApi } from '../../api/client';
import { errorText } from '../../utils/errorText';
import { sourceLabel } from '../../i18n/guides';
import { useToast } from '../common/Toast';

/** 会话 id 很长：只显示开头一段，悬停看完整的 */
const short = (s: string) => (s.length > 18 ? `${s.slice(0, 14)}…` : s);

interface Props {
  skill: SkillView;
  onClose: () => void;
}

/** 调用记录详情面板：一个 skill 历史被调用的情况，按时间倒序。 */
export function UsagePanel({ skill, onClose }: Props) {
  const { lang, t } = useI18n();
  const entered = useEntered();
  const panel = useRef<HTMLDivElement>(null);

  useDialog(panel, onClose);
  const toast = useToast();
  const reveal = async (file: string) => {
    try {
      await lynxApi.revealUsage(file);
    } catch (err) {
      toast(errorText(err, t));
    }
  };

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
                    {ev.agent && <em className="um-ag">{sourceLabel(ev.agent, lang)}</em>}
                    {ev.project && <em title={ev.project}>{short(ev.project)}</em>}
                    {ev.entrypoint && <em className="um-ep">{ev.entrypoint}</em>}
                    {ev.confidence === 'suspected' && (
                      <em className="um-sus" title={t('usage.suspectedTip')}>
                        {t('usage.suspected')}
                      </em>
                    )}
                  </span>
                  {ev.file && (
                    <button type="button" className="um-open" title={t('usage.revealTip')} onClick={() => void reveal(ev.file!)}>
                      {t('usage.reveal')}
                    </button>
                  )}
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
