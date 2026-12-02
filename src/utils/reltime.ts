/** 相对 / 绝对时间格式化。输入 ISO 时间串，输出人话。 */

export type Lang = 'zh' | 'en';

/** 相对时间：刚刚 / X 分钟前 / X 小时前 / X 天前 / 具体日期 */
export function relTime(iso: string, lang: Lang): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const diff = Date.now() - d.getTime();
  const min = Math.floor(diff / 60000);
  if (min < 1) return lang === 'zh' ? '刚刚' : 'just now';
  if (min < 60) return lang === 'zh' ? `${min} 分钟前` : `${min}m ago`;
  const h = Math.floor(min / 60);
  if (h < 24) return lang === 'zh' ? `${h} 小时前` : `${h}h ago`;
  const day = Math.floor(h / 24);
  if (day < 7) return lang === 'zh' ? `${day} 天前` : `${day}d ago`;
  return d.toLocaleDateString(lang === 'zh' ? 'zh-CN' : 'en-US');
}

/** 绝对时间：时间线里用，带年月日和时分 */
export function absTime(iso: string, lang: Lang): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}
