import { useState } from 'react';
import { lynxApi } from '../../api/client';
import type { Installation, InstallChoice } from '../../domain/installations';
import type { IssueRef } from '../../domain/plans';
import { useI18n } from '../../i18n/I18nProvider';
import { sourceLabel } from '../../i18n/guides';
import { errorText } from '../../utils/errorText';
import { FolderIcon } from '../common/Icons';
import { useToast } from '../common/Toast';

interface Props {
  group: Installation;
  choice?: InstallChoice | null;
  refs?: IssueRef[];
  onIgnore: (refs: IssueRef[], reason: string) => Promise<void>;
  onChoice: (choice: InstallChoice | null) => void;
  flash: boolean;
  focused: boolean;
}

export function InstallationRow({ group, choice, onChoice, flash, focused, refs, onIgnore }: Props) {
  const { t, lang } = useI18n();
  const toast = useToast();
  const { name, versions, count, filter, conflict, differentVersions } = group;
  const [expanded, setExpanded] = useState(focused);
  const [opening, setOpening] = useState('');
  const [reason, setReason] = useState('');
  const [picked, setPicked] = useState(filter === 'identical' ? versions[0].canonical : '');
  const path = choice?.path ?? picked;
  const version = versions.find((v) => v.writable.some((entry) => entry.path === path));
  const status = filter === 'shared' ? 'hm.shared' : filter === 'identical' ? 'hm.identical'
    : differentVersions ? 'hm.versionDiff' : 'hm.contentDiff';
  const label = (v: typeof versions[number]) => v.version
    ? t('hm.cv.verv', { v: v.version, h: v.content_hash.slice(0, 8) })
    : t('hm.cv.ver', { h: v.content_hash.slice(0, 8) });

  const open = async (location: string) => {
    setOpening(location);
    try {
      await lynxApi.hubOpen(location);
    } catch (err) {
      toast(t('hm.tip.fail', { why: errorText(err, t) }));
    } finally {
      setOpening('');
    }
  };

  return (
    <div data-hm={name} className={`hm-cs${choice ? ' selected' : ''}${flash ? ' flash' : ''}`}>
      <button type="button" className="hm-row" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        <b>{name}</b>
        <span>{t('hm.copies', { n: count })}</span>
        {conflict && <strong>{t('hm.callConflict')}</strong>}
        <span>{t(status)}</span>
        {choice && <em>{t(choice.action === 'share' ? 'hm.share' : 'hm.disable')}</em>}
        {choice === null && <em>{t('hm.independent')}</em>}
      </button>
      {expanded && (
        <div className="hm-body">
          {filter === 'review' && (
            <details className="hm-compare">
              <summary>{t('hm.diffs')} · {versions[0].differences.length}</summary>
              {versions[0].differences.map((file) => (
                <div key={file}>
                  <b>{file}</b>
                  {versions.map((v) => {
                    const item = v.files?.[file];
                    return (
                      <code key={v.id}>
                        {label(v)} · {!item ? t('hm.missing') : item[0] === 'dir' ? t('hm.dir')
                          : item[0] === 'link' ? '→ ' + item[1]
                          : item[1].slice(0, 12) + ' · ' + t('hm.execBits') + ' ' + item[2].toString(8).padStart(3, '0')}
                      </code>
                    );
                  })}
                </div>
              ))}
            </details>
          )}
          {filter !== 'shared' && <p>{t(filter === 'review' ? 'hm.pickKeep' : 'hm.pickPosition')}</p>}
          {versions.map((v) => (
            <div key={v.id} className="hm-version">
              <b>{label(v)}</b>
              {v.mtime > 0 && <span>{t('hm.cv.mtime', { d: new Date(v.mtime * 1000).toLocaleDateString(lang) })}</span>}
              {v.recommended && <em>{t(v.reason === 'version' ? 'hm.cv.recV' : 'hm.cv.recM')}</em>}
              {v.writable.map((entry) => (
                <div key={entry.path} className="hm-location">
                  <label>
                    {filter !== 'shared' && (
                      <input type="radio" name={`keep-${name}`} checked={path === entry.path} onChange={() => {
                        setPicked(entry.path);
                        if (choice) onChoice({ ...choice, version: v.id, path: entry.path });
                      }} />
                    )}
                    <span>
                      {sourceLabel(entry.agent, lang)} · {t(entry.scope === 'project' ? 'hm.project' : 'hm.user')}{entry.link && ' · ' + t('hm.symlink')}
                      <code>{entry.path}</code>
                    </span>
                  </label>
                  <button type="button" className="hm-tip-o" title={t('hm.tip.open')}
                    aria-label={t('hm.tip.open') + ' ' + entry.path} disabled={!!opening} onClick={() => void open(entry.path)}>
                    <FolderIcon />
                  </button>
                </div>
              ))}
            </div>
          ))}
          {filter !== 'shared' && (
            <div className="hm-actions" role="group" aria-label={name}>
              <button type="button" aria-pressed={!choice} onClick={() => onChoice(null)}>{t('hm.independent')}</button>
              {(['share', 'disable'] as const).map((action) => (
                <button key={action} type="button" disabled={!version} aria-pressed={choice?.action === action}
                  onClick={() => version && onChoice({ action, version: version.id, path })}>
                  {t(action === 'share' ? 'hm.share' : 'hm.disable')}
                </button>
              ))}
            </div>
          )}
          {conflict && !choice && !!refs?.length && (
            <details className="hm-ignore">
              <summary>{t('w.ign')}</summary>
              <p>{t('w.ignPrev')}</p>
              <div className="hm-tools">
                <input className="hm-input" value={reason} maxLength={200} placeholder={t('w.ignReason')}
                  aria-label={t('w.ignReason')} onChange={(event) => setReason(event.target.value)} />
                <button type="button" className="hm-all" onClick={() => void onIgnore(refs, reason)}>{t('hm.ignore')}</button>
              </div>
            </details>
          )}
        </div>
      )}
    </div>
  );
}
