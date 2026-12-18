import { ApiError } from '../api/client';
import type { UiKey } from '../i18n/ui';

/** 前端自己产生的错误码 → 界面文案。引擎返回的错误本身就是给人看的提示，原样显示。 */
const CODES: Record<string, UiKey> = {
  'engine-unreachable': 'offline',
  'engine-timeout': 'err.timeout',
  // 引擎不认识这个接口：前端热更新了、引擎还是旧进程（引擎不会热更新）
  'not found': 'err.oldEngine',
};

export function errorText(err: unknown, t: (key: UiKey) => string): string {
  if (err instanceof ApiError && err.message in CODES) return t(CODES[err.message]);
  return err instanceof Error ? err.message : String(err);
}
