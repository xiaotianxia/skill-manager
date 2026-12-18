import { useCallback, useEffect, useState, useRef } from 'react';
import { Dashboard } from './components/dashboard/Dashboard';
import { useToast } from './components/common/Toast';
import { Governance } from './components/governance/Governance';
import { Inventory, type Filter as InvFilter } from './components/inventory/Inventory';
import { Header } from './components/layout/Header';
import { UsagePanel } from './components/inventory/UsagePanel';
import { CapPanel } from './components/inventory/CapPanel';
import { ScanOverlay } from './components/common/ScanOverlay';
import { Wizard } from './components/wizard/Wizard';
import { BackupPanel } from './components/backup/BackupPanel';
import { HubMergeDrawer } from './components/governance/HubMergeDrawer';
import { lynxApi } from './api/client';
import type { ScanResult } from './api/types';
import type { Kind } from './domain/kinds';
import type { SkillView } from './domain/model';
import type { WizardPlan } from './domain/plans';
import type { View } from './domain/view';
import { useScan } from './hooks/useScan';
import { useTheme } from './hooks/useTheme';
import { useI18n } from './i18n/I18nProvider';

interface OpenWizard {
  plan: WizardPlan;
  count: number;
}

export default function App() {
  const { t } = useI18n();
  const toast = useToast();
  const { toggle: toggleTheme } = useTheme();
  const { model, status, scanning, background, refreshFailed, refresh, applyScan } = useScan();

  const [view, setView] = useState<View>('dash');
  // 只有打开应用时那一屏播入场动画；之后切换 tab（含从概览跳转）都不再播，避免视觉疲劳。
  // 第一次切换后在根元素上打标记，CSS 据此关掉各视图里的入场动画
  const firstView = useRef(true);
  useEffect(() => {
    if (firstView.current) {
      firstView.current = false;
      return;
    }
    document.documentElement.setAttribute('data-calm', '');
  }, [view]);
  const [openKinds, setOpenKinds] = useState<ReadonlySet<Kind>>(() => new Set<Kind>(['sec']));
  // goIssue 要知道卡片原来是否已展开：从收起到展开时 useRevealOnOpen 会负责滚动
  const openRef = useRef(openKinds);
  openRef.current = openKinds;
  const [wizard, setWizard] = useState<OpenWizard | null>(null);
  const [usageSkill, setUsageSkill] = useState<SkillView | null>(null);
  const [capSkill, setCapSkill] = useState<SkillView | null>(null);
  const [backupsOpen, setBackupsOpen] = useState(false);
  const [hubMergeOpen, setHubMergeOpen] = useState(false);
  // 跳到「全部技能」：定位某个 skill / 带上状态筛选。n 递增，同一个目标再点一次也会重新生效
  const [invFocus, setInvFocus] = useState<{ id: string; n: number } | null>(null);
  const [invPreset, setInvPreset] = useState<{ filter: InvFilter; n: number } | null>(null);

  const changeView = useCallback((next: View) => {
    setView(next);
    // 外层不再滚动，滚动发生在 main 里
    document.querySelector('main')?.scrollTo({ top: 0, behavior: 'smooth' });
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }, []);

  const [hubFocus, setHubFocus] = useState<string | null>(null);
  const goIssue = useCallback((kind?: Kind) => {
    if (kind === 'name') {
      setView('gov');
      setHubFocus(null);
      setHubMergeOpen(true);
      return;
    }
    // 卡片本来收起：展开时 useRevealOnOpen 会滚到它，这里不再另滚一次，免得两段滚动互相抢
    const wasOpen = !!kind && openRef.current.has(kind);
    if (kind) setOpenKinds((prev) => new Set(prev).add(kind));
    setView('gov');
    if (kind && wasOpen) {
      window.setTimeout(
        () => document.getElementById(`iss-${kind}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }),
        120,
      );
    }
  }, []);

  const locate = useCallback((id: string) => {
    setView('inv');
    setInvFocus((prev) => ({ id, n: (prev?.n ?? 0) + 1 }));
  }, []);

  // 从图谱直接打开收拢向导，并滚到某个技能名
  const goHub = useCallback((name: string) => {
    setView('gov');
    setHubFocus(name);
    setHubMergeOpen(true);
  }, []);

  const goInventory = useCallback(
    (filter: InvFilter) => {
      changeView('inv');
      setInvPreset((prev) => ({ filter, n: (prev?.n ?? 0) + 1 }));
    },
    [changeView],
  );

  const toggleKind = useCallback((kind: Kind) => {
    setOpenKinds((prev) => {
      const next = new Set(prev);
      if (!next.delete(kind)) next.add(kind);
      return next;
    });
  }, []);

  const runKind = useCallback(
    (kind: Kind) => {
      const plan = model?.plans[kind];
      if (!plan) return;
      setWizard({ plan, count: model.kinds.find((k) => k.kind === kind)?.count ?? plan.items.length });
    },
    [model],
  );

  const rescan = useCallback(async () => {
    try {
      const next = await refresh();
      toast(t('toast', { total: next.stats.total }));
    } catch {
      toast(t('offline'));
    }
  }, [refresh, toast, t]);

  // 托盘菜单「重新扫描」由壳发 lynx:rescan 事件过来：任何页面都能触发，正在扫描时忽略
  useEffect(() => {
    const onTray = () => {
      if (!scanning) void rescan();
    };
    window.addEventListener('lynx:rescan', onTray);
    return () => window.removeEventListener('lynx:rescan', onTray);
  }, [rescan, scanning]);

  // 引擎意外退出后壳会自动重启它，端口和 token 都换了新的（壳已经改好 window.__LYNX__）：这里重新扫描一次，把界面接上
  useEffect(() => {
    const onRestarted = () => {
      refresh()
        .then(() => toast(t('engine.restarted')))
        .catch(() => toast(t('offline')));
    };
    window.addEventListener('lynx:engine-restarted', onRestarted);
    return () => window.removeEventListener('lynx:engine-restarted', onRestarted);
  }, [refresh, toast, t]);

  /** 所有写盘接口（修复、收拢、恢复备份、取消忽略）都会带回最新扫描结果，统一走 applyScan；只有引擎顺带扫描失败、没带回时才全盘重扫 */
  const afterApply = useCallback(
    (scan?: ScanResult) => {
      if (scan) applyScan(scan);
      else refresh().catch(() => undefined);
    },
    [applyScan, refresh],
  );

  const restoreIgnore = useCallback(
    async (keys: string[]) => {
      try {
        const r = await lynxApi.restoreIgnores(keys);
        afterApply(r.scan);
        toast(t('gov.ign.done', { n: r.restored }));
      } catch {
        toast(t('offline'));
      }
    },
    [afterApply, toast, t],
  );

  return (
    <>
      <div className="shell">
        <Header
          view={view}
          onView={changeView}
          counts={{ inv: model?.stats.total ?? 0, gov: model?.stats.findings ?? 0 }}
          onToggleTheme={toggleTheme}
          onBackups={() => setBackupsOpen(true)}
        />
        <main className={view === 'dash' ? 'fit' : undefined}>
          {model ? (
            <>
              <Dashboard model={model} active={view === 'dash'} scanning={scanning} refreshFailed={refreshFailed} onRescan={rescan} onGo={goIssue} onInventory={goInventory} onLocate={locate} onGoHub={goHub} />
              <Inventory
                skills={model.skills}
                categories={model.categories}
                active={view === 'inv'}
                focus={invFocus}
                preset={invPreset}
                onShowUsage={setUsageSkill}
                onShowCaps={setCapSkill}
              />
              <Governance
                kinds={model.kinds}
                active={view === 'gov'}
                openKinds={openKinds}
                onToggle={toggleKind}
                onRun={runKind}
                onHub={() => {
                  setHubFocus(null);
                  setHubMergeOpen(true);
                }}
                hubCount={model.installationCount}
                plans={model.plans}
                skills={model.skills}
                onLocate={locate}
                ignored={model.ignored}
                onRestoreIgnore={restoreIgnore}
              />
            </>
          ) : (
            <div className="empty">
              {/* 启动扫描时进度由全屏遮罩显示，这里留空，避免两处同时出现 */}
              {status === 'offline' ? t('offline') : scanning ? null : t('loading')}
            </div>
          )}
        </main>
      </div>
      {wizard && (
        <Wizard plan={wizard.plan} count={wizard.count} onClose={() => setWizard(null)} onApplied={afterApply} />
      )}
      {usageSkill && <UsagePanel skill={usageSkill} onClose={() => setUsageSkill(null)} />}
      {capSkill && <CapPanel skill={capSkill} onClose={() => setCapSkill(null)} />}
      {backupsOpen && <BackupPanel onClose={() => setBackupsOpen(false)} onRestored={afterApply} />}
      {hubMergeOpen && (
        <HubMergeDrawer
          focus={hubFocus}
          conflicts={model?.plans.name?.items}
          onClose={() => setHubMergeOpen(false)}
          onApplied={afterApply}
          onOpenBackups={() => {
            setHubMergeOpen(false);
            setBackupsOpen(true);
          }}
        />
      )}
      {/* 扫描时统一用全屏遮罩，启动时的首次扫描也一样 */}
      {scanning && !background && <ScanOverlay />}
    </>
  );
}
