import type { CSSProperties } from 'react';

/** React 的 style 类型不认 CSS 自定义属性（--d、--i 这类动画延迟变量），统一在这里转一次 */
export const cssVars = (vars: Record<string, string | number>): CSSProperties => vars as CSSProperties;
