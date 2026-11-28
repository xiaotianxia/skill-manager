import { createElement } from 'react';

type Tag = 'span' | 'p' | 'h1' | 'h4' | 'div';

/**
 * 渲染 src/i18n 里的静态文案（带 <em>/<br>/<code>）。
 * 只给应用自带的字符串用；磁盘上读来的 skill 名称、描述、报错一律当普通文本渲染，不能走这里。
 */
export function Rich({ html, as = 'span', className }: { html: string; as?: Tag; className?: string }) {
  return createElement(as, { className, dangerouslySetInnerHTML: { __html: html } });
}
