import { useCallback, useState } from 'react';

/** 大列表分批显示：先给 page 条，需要时再加。数据量大时不一次性把几千行挂到 DOM 上。 */
export function useProgressive<T>(items: readonly T[], page = 50) {
  const [limit, setLimit] = useState(page);
  const more = useCallback(() => setLimit((n) => n + page * 2), [page]);
  const shown = items.length > limit ? items.slice(0, limit) : items;
  return { shown, rest: items.length - shown.length, more };
}
