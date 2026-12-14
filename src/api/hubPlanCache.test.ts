import { beforeEach, describe, expect, it, vi } from 'vitest';

const { hubPlan } = vi.hoisted(() => ({ hubPlan: vi.fn() }));
vi.mock('./client', () => ({ lynxApi: { hubPlan: () => hubPlan() } }));

import { invalidateHubPlan, loadHubPlan, peekHubPlan } from './hubPlanCache';

describe('hubPlanCache', () => {
  beforeEach(() => {
    invalidateHubPlan();
    hubPlan.mockReset();
    hubPlan.mockResolvedValue({ hub_default: '~/.agents/skills', hub: '~/.agents/skills', groups: [] });
  });

  it('命中缓存不再发请求', async () => {
    await loadHubPlan();
    await loadHubPlan();
    expect(hubPlan).toHaveBeenCalledTimes(1);
    expect(peekHubPlan()).not.toBeNull();
  });

  it('作废后重新请求；force 跳过缓存', async () => {
    await loadHubPlan();
    invalidateHubPlan();
    await loadHubPlan();
    expect(hubPlan).toHaveBeenCalledTimes(2);
    await loadHubPlan({ force: true });
    expect(hubPlan).toHaveBeenCalledTimes(3);
  });

  it('同时发起只请求一次', async () => {
    await Promise.all([loadHubPlan(), loadHubPlan(), loadHubPlan()]);
    expect(hubPlan).toHaveBeenCalledTimes(1);
  });

  it('失败后不留缓存，下次重试', async () => {
    hubPlan.mockRejectedValueOnce(new Error('offline'));
    await expect(loadHubPlan()).rejects.toThrow('offline');
    expect(peekHubPlan()).toBeNull();
    await loadHubPlan();
    expect(hubPlan).toHaveBeenCalledTimes(2);
  });
});
