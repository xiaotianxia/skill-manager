import { ApiError } from '../api/client';
import type { UiKey } from '../i18n/ui';

/** 前端自己产生的错误码 → 界面文案。引擎返回的错误本身就是给人看的提示，原样显示。 */
const CODES: Record<string, UiKey> = {
  'engine-unreachable': 'offline',
  'engine-timeout': 'err.timeout',
};

export function errorText(err: unknown, t: (key: UiKey) => string): string {
  if (err instanceof ApiError && err.message in CODES) return t(CODES[err.message]);
  return err instanceof Error ? err.message : String(err);
}
