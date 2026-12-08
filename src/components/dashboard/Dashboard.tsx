import { useState } from 'react';
import type { Kind } from '../../domain/kinds';
import type { Model } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { AlertIcon, BoxSolidIcon, MoonIcon, ShieldIcon } from '../common/Icons';
import { UsageBoard } from './UsageBoard';
import { HealthRing } from './HealthRing';
import { Hero } from './Hero';
import { IssueSpread } from './IssueSpread';
import { KpiCard } from './KpiCard';
import { PriorityList } from './PriorityList';

interface Props {
  model: Model;
  active: boolean;
  scanning: boolean;
  onRescan: () => void;
  onGo: (kind?: Kind) => void;
}

/** 大盘：英雄区 + 健康环 + 四个指标 + 三张明细卡片（便当盒布局） */
export function Dashboard({ model, active, scanning, onRescan, onGo }: Props) {
  const { t } = useI18n();
  const { stats } = model;
  // 悬浮在「优先处理」的哪一项上：与它有关的石头在左侧石堆里亮起
  const [activePriority, setActivePriority] = useState<string | null>(null);

  return (
    <section className={active ? 'view on' : 'view'} id="v-dash">
      <div className="bento">
        <Hero model={model} scanning={scanning} onRescan={onRescan} onGovern={() => onGo(model.kinds[0]?.kind)} />
        <HealthRing
          health={model.health}
          level={model.level}
          active={active}
          breakdown={model.breakdown}
          trend={model.trend}
        />
        <KpiCard tone="blue" icon={<BoxSolidIcon />} value={stats.total} label={t('k1')} delay={2} active={active} />
        <KpiCard tone="sun" icon={<AlertIcon />} value={model.kinds.length} label={t('k2')} delay={3} active={active} />
        <KpiCard tone="slate" icon={<MoonIcon />} value={stats.unknownSource} label={t('k3')} delay={4} active={active} />
        <KpiCard tone="coral" icon={<ShieldIcon />} value={stats.risky} label={t('k4')} delay={5} active={active} />
        <UsageBoard skills={model.skills} priority={model.priority} activePriority={activePriority} />
        <IssueSpread kinds={model.kinds} onGo={onGo} />
        <PriorityList items={model.priority} active={activePriority} onHover={setActivePriority} />
      </div>
    </section>
  );
}
