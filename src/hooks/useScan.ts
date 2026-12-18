import { useCallback, useEffect, useRef, useState } from 'react';
import { lynxApi } from '../api/client';
import { invalidateHubPlan, refreshHubPlan } from '../api/hubPlanCache';
import type { ScanResult } from '../api/types';
import { buildModel, type Model } from '../domain/model';

export type ScanStatus = 'loading' | 'ready' | 'offline';
const MAX_AGE_SECONDS = 15 * 60;

/** 向引擎要扫描结果并整理成视图模型。启动时先用上次存下的结果，没有才全盘扫描；首次扫描失败会自动重试一次（引擎刚拉起时可能还没就绪）。 */
export function useScan() {
  const [model, setModel] = useState<Model | null>(null);
  const [status, setStatus] = useState<ScanStatus>('loading');
  // 启动即开始首次扫描，初值为 true，遮罩第一帧就在，不会先闪一下「正在读取…」
  const [scanning, setScanning] = useState(true);
  const [background, setBackground] = useState(false);
  const [refreshFailed, setRefreshFailed] = useState(false);
  const generation = useRef(0);
  const alive = useRef(true);

  const refresh = useCallback(async (quiet = false): Promise<Model> => {
    const request = ++generation.current;
    setBackground(quiet);
    setRefreshFailed(false);
    setScanning(true);
    // 修复 / 收拢 / 恢复备份 / 手动重扫都会走到这里：磁盘状态可能变了，先作废收拢候选的缓存
    invalidateHubPlan();
    try {
      const next = buildModel(await lynxApi.scan());
      if (generation.current !== request) return next;
      // 扫描完成后在后台重新加载并缓存，下次打开图谱拿到的就是治理后的数据
      refreshHubPlan();
      if (alive.current) {
        setModel(next);
        setStatus('ready');
      }
      return next;
    } catch (err) {
      if (alive.current && generation.current === request) {
        setRefreshFailed(true);
        setStatus((s) => (s === 'ready' ? 'ready' : 'offline'));
      }
      throw err;
    } finally {
      if (alive.current && generation.current === request) setScanning(false);
    }
  }, []);

  /** 治理后引擎直接带回更新好的扫描结果：就地刷新大盘，不再全盘扫描、也不弹扫描遮罩。收拢候选的缓存作废，打开时再读 */
  const applyScan = useCallback((scan: ScanResult) => {
    generation.current++;
    setScanning(false);
    setRefreshFailed(false);
    invalidateHubPlan();
    const next = buildModel(scan);
    if (alive.current) {
      setModel(next);
      setStatus('ready');
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    const initial = ++generation.current;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const fullScan = () => {
      refresh().catch(() => {
        if (alive.current && generation.current === initial + 1) {
          timer = setTimeout(() => {
            if (generation.current === initial + 1) void refresh().catch(() => undefined);
          }, 1500);
        }
      });
    };
    // 上次扫描过且有结果：直接用，不再全盘扫描。没扫过 / 结果作废 / 引擎还没就绪 / 缓存建模失败，才真正扫一次
    lynxApi
      .lastScan()
      .then((r) => {
        if (!alive.current || generation.current !== initial) return;
        if (!r.cached || !r.scan) {
          fullScan();
          return;
        }
        setModel(buildModel(r.scan));
        setStatus('ready');
        const age = Date.now() / 1000 - (r.scan.scanned_at ?? 0);
        if (!Number.isFinite(age) || age < 0 || age >= MAX_AGE_SECONDS) {
          void refresh(true).catch(() => undefined);
        } else {
          setScanning(false);
        }
      })
      .catch(() => {
        if (alive.current && generation.current === initial) fullScan();
      });
    return () => {
      alive.current = false;
      if (timer) clearTimeout(timer);
    };
  }, [refresh]);

  return { model, status, scanning, background, refreshFailed, refresh, applyScan };
}
