import { useCallback, useEffect, useRef, useState } from 'react';
import { lynxApi } from '../api/client';
import { invalidateHubPlan, refreshHubPlan } from '../api/hubPlanCache';
import { buildModel, type Model } from '../domain/model';

export type ScanStatus = 'loading' | 'ready' | 'offline';

/** 向引擎要一次扫描结果并整理成视图模型。首次加载失败会自动重试一次（引擎刚拉起时可能还没就绪）。 */
export function useScan() {
  const [model, setModel] = useState<Model | null>(null);
  const [status, setStatus] = useState<ScanStatus>('loading');
  // 启动即开始首次扫描，初值为 true，遮罩第一帧就在，不会先闪一下「正在读取…」
  const [scanning, setScanning] = useState(true);
  const alive = useRef(true);

  const refresh = useCallback(async (): Promise<Model> => {
    setScanning(true);
    // 修复 / 收拢 / 恢复备份 / 手动重扫都会走到这里：磁盘状态可能变了，先作废收拢候选的缓存
    invalidateHubPlan();
    try {
      const next = buildModel(await lynxApi.scan());
      // 扫描完成后在后台重新加载并缓存，下次打开图谱拿到的就是治理后的数据
      refreshHubPlan();
      if (alive.current) {
        setModel(next);
        setStatus('ready');
      }
      return next;
    } catch (err) {
      if (alive.current) setStatus((s) => (s === 'ready' ? 'ready' : 'offline'));
      throw err;
    } finally {
      if (alive.current) setScanning(false);
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    refresh().catch(() => {
      timer = setTimeout(() => refresh().catch(() => undefined), 1500);
    });
    return () => {
      alive.current = false;
      if (timer) clearTimeout(timer);
    };
  }, [refresh]);

  return { model, status, scanning, refresh };
}
