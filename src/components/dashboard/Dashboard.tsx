import { useState } from 'react';
import type { Kind } from '../../domain/kinds';
import type { Model } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import type { Filter } from '../inventory/Inventory';
import { BoxSolidIcon, MoonIcon, ShieldCheckIcon, ShieldIcon } from '../common/Icons';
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
  refreshFailed: boolean;
  onRescan: () => void;
  onGo: (kind?: Kind) => void;
  /** 跳到「全部技能」并带上状态筛选 */
  onInventory: (filter: Filter) => void;
  /** 跳到某个 skill 的卡片 */
  onLocate: (id: string) => void;
  /** 跳到「待处理」里的多份安装卡片，定位到某个技能名 */
  onGoHub: (name: string) => void;
}

/** 大盘：英雄区 + 健康环 + 四个指标 + 三张明细卡片（便当盒布局）。四个指标都能点，各自跳到对应的列表 */
export function Dashboard({ model, active, scanning, refreshFailed, onRescan, onGo, onInventory, onLocate, onGoHub }: Props) {
  const { t } = useI18n();
  const { stats } = model;
  // 悬浮在「优先处理」的哪一项上：与它有关的石头在左侧石堆里亮起
  const [activePriority, setActivePriority] = useState<string | null>(null);
  // 与问题分布、待处理页用同一个数（向导里要逐项处理的条数）
  const count = (kind: Kind) => model.kinds.find((k) => k.kind === kind)?.count ?? 0;

  return (
    <section className={active ? 'view on' : 'view'} id="v-dash">
      <div className="bento">
        <Hero model={model} scanning={scanning} refreshFailed={refreshFailed} onRescan={onRescan} onGovern={() => onGo(model.kinds[0]?.kind)} />
        <HealthRing
          health={model.health}
          level={model.level}
          active={active}
          breakdown={model.breakdown}
          trend={model.trend}
        />
        <KpiCard tone="blue" icon={<BoxSolidIcon />} value={stats.total} label={t('k1')} delay={2} active={active} onClick={() => onInventory('all')} />
        <KpiCard tone="mint" icon={<ShieldCheckIcon />} value={stats.ok} label={t('k2')} delay={3} active={active} onClick={() => onInventory('ok')} />
        <KpiCard tone="sand" icon={<MoonIcon />} value={count('use')} label={t('k3')} delay={4} active={active} onClick={() => onGo('use')} />
        <KpiCard tone="coral" icon={<ShieldIcon />} value={count('sec')} label={t('k4')} delay={5} active={active} onClick={() => onGo('sec')} />
        <UsageBoard active={active} skills={model.skills} priority={model.priority} activePriority={activePriority} unusedN={count("use")} onGoHub={onGoHub} />
        <IssueSpread kinds={model.kinds} onGo={onGo} />
        <PriorityList items={model.priority} active={activePriority} onHover={setActivePriority} onPick={onLocate} />
      </div>
    </section>
  );
}
