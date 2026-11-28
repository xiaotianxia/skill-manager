import { useCallback, useEffect, useRef, useState } from 'react';
import { lynxApi } from '../api/client';
import { buildModel, type Model } from '../domain/model';

export type ScanStatus = 'loading' | 'ready' | 'offline';

/** 向引擎要一次扫描结果并整理成视图模型。首次加载失败会自动重试一次（引擎刚拉起时可能还没就绪）。 */
export function useScan() {
  const [model, setModel] = useState<Model | null>(null);
  const [status, setStatus] = useState<ScanStatus>('loading');
  const [scanning, setScanning] = useState(false);
  const alive = useRef(true);

  const refresh = useCallback(async (): Promise<Model> => {
    setScanning(true);
    try {
      const next = buildModel(await lynxApi.scan());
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
