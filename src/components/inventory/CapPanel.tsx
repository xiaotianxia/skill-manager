import { useRef } from 'react';
import type { CapItem } from '../../api/types';
import { capTags } from '../../domain/caps';
import type { SkillView } from '../../domain/model';
import { useDialog } from '../../hooks/useDialog';
import { useEntered } from '../../hooks/useEntered';
import { useI18n } from '../../i18n/I18nProvider';
import type { UiKey } from '../../i18n/ui';
import { CloseIcon } from '../common/Icons';

const CLASSES = ['credential', 'browser', 'keychain', 'agent-config', 'shell-rc', 'secret-env', 'system', 'outside'];
const clsKey = (c?: string): UiKey => `cap.cls.${c && CLASSES.includes(c) ? c : 'outside'}` as UiKey;

const SECTIONS = ['net', 'read', 'write', 'exec', 'env'] as const;
type Section = (typeof SECTIONS)[number];

interface Props {
  skill: SkillView;
  onClose: () => void;
}

/** 能力清单详情：这个 skill 的脚本和代码块里检测到的外联、目录外读写、命令、密钥类环境变量，带证据行。只是信息，不是问题。 */
export function CapPanel({ skill, onClose }: Props) {
  const { t } = useI18n();
  const entered = useEntered();
  const panel = useRef<HTMLDivElement>(null);
  useDialog(panel, onClose);

  const caps = skill.caps ?? {};
  const tags = capTags(skill.caps);
  const tools = skill.allowedTools ?? null;
  const sections = SECTIONS.map((sec) => [sec, caps[sec] ?? []] as const).filter(([, items]) => items.length > 0);

  const head = (sec: Section, x: CapItem) => {
    switch (sec) {
      case 'net':
        return (
          <>
            {x.host || t('cap.hostUnknown')}
            {x.method && <em>{x.method}</em>}
            {x.from === 'file' && <em>{t('cap.from')}</em>}
          </>
        );
      case 'read':
      case 'write':
        return (
          <>
            {x.path}
            <em>{t(clsKey(x.class))}</em>
            {x.op === 'ref' && <em>{t('cap.op.ref')}</em>}
          </>
        );
      case 'exec':
        return <>{x.cmd}</>;
      case 'env':
        return <>{x.name}</>;
    }
  };

  return (
    <>
      <div className={entered ? 'scrim on' : 'scrim'} onClick={onClose} />
      <div ref={panel} className={`wiz um cp${entered ? ' on' : ''}`} role="dialog" aria-modal="true" aria-labelledby="cpT" tabIndex={-1}>
        <header className="wh">
          <div>
            <h3 id="cpT">{skill.name}</h3>
            <p>{tags.map((g) => t(g.key, g.vars)).join(' · ')}</p>
          </div>
          <button type="button" className="wx" aria-label={t('cap.close')} onClick={onClose}>
            <CloseIcon />
          </button>
        </header>
        <p className="um-sub">{t('cap.sub')}</p>
        <div className="cp-body">
          <section className="cp-sec">
            <h4>{t('cap.sec.tools')}</h4>
            {tools === null ? (
              <p className="cp-none">{t('cap.tools.none')}</p>
            ) : tools.length === 0 ? (
              <p className="cp-none">{t('cap.tools.empty')}</p>
            ) : (
              <div className="cp-tools">
                {tools.map((x) => (
                  <code key={x}>{x}</code>
                ))}
              </div>
            )}
          </section>
          {sections.length === 0 && <div className="um-empty">{t('cap.empty')}</div>}
          {sections.map(([sec, items]) => (
            <section key={sec} className="cp-sec">
              <h4>{t(`cap.sec.${sec}`)}</h4>
              <ul className="cp-list">
                {items.map((x, i) => (
                  <li key={i} className={x.where === 'doc' ? 'cp-doc' : undefined}>
                    <div className="cp-h">{head(sec, x)}</div>
                    <div className="cp-at">
                      {`${x.file}:${x.line}`}
                      {' · '}
                      {t(`cap.w.${x.where}`)}
                      {x.linked ? ` · ${t('cap.linked')}` : ''}
                    </div>
                    <code>{x.snippet}</code>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          {caps.truncated && <p className="cp-none">{t('cap.trunc', { n: 40 })}</p>}
        </div>
      </div>
    </>
  );
}
