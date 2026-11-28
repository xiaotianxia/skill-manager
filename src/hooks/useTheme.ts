import { useCallback, useEffect, useState } from 'react';

export type Theme = 'light' | 'dark';

/** 主题写在 <html data-theme>，样式表按它切换配色 */
export function useTheme() {
  const [theme, setTheme] = useState<Theme>('light');
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const toggle = useCallback(() => setTheme((t) => (t === 'dark' ? 'light' : 'dark')), []);
  return { theme, toggle };
}
