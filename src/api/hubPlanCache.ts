import { lynxApi } from './client';
import type { HubPlan } from './types';

/**
 * 收拢候选的前端缓存：引擎侧一次全量扫描要 10+ 秒，缓存后图谱抽屉可以秒开。
 * 磁盘一旦被治理（修复 / 收拢 / 恢复备份 / 手动重扫）就必须作废，否则会一直渲染治理前的那一帧。
 * generation 用来挡住「作废之前发出、作废之后才回来」的旧响应，不让它把旧数据写回缓存。
 */
let cached: HubPlan | null = null;
let inflight: Promise<HubPlan> | null = null;
let generation = 0;

export function peekHubPlan(): HubPlan | null {
  return cached;
}

/**
 * 有缓存直接返回（force 时除外）；同时只发一个请求，成功后写入缓存；请求期间被作废的话，丢弃这次结果并重新请求。
 * 治理页、图谱、看板都会调它预热：不查缓存的话，每次切页都让引擎重跑一次 10 秒以上的全量扫描。
 */
export function loadHubPlan({ force = false }: { force?: boolean } = {}): Promise<HubPlan> {
  if (cached && !force) return Promise.resolve(cached);
  if (!inflight) {
    const gen = generation;
    const req: Promise<HubPlan> = lynxApi
      .hubPlan()
      .then((plan) => {
        if (gen !== generation) return loadHubPlan();
        cached = plan;
        return plan;
      })
      .finally(() => {
        if (inflight === req) inflight = null;
      });
    inflight = req;
  }
  return inflight;
}

/** 磁盘状态变了：清掉缓存，并让所有进行中的旧请求作废 */
export function invalidateHubPlan(): void {
  cached = null;
  inflight = null;
  generation += 1;
}

/** 作废后立刻在后台重新加载并缓存，下次打开图谱就是治理后的数据 */
export function refreshHubPlan(): void {
  invalidateHubPlan();
  loadHubPlan().catch(() => undefined);
}
