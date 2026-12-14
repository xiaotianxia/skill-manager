import { useEffect, useRef } from 'react';

const FOCUSABLE =
  'a[href],area[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';

/** 当前打开的对话框，后打开的在最后：只有最上面那个响应 Tab 和 Esc */
const stack: object[] = [];

/**
 * 抽屉 / 对话框的统一键盘行为：
 * - 打开时把焦点移到面板上；关闭后把焦点还给打开它的那个元素
 * - Tab / Shift+Tab 在面板内循环，不会跑到背后的页面
 * - Esc 一律调用 onEscape（各抽屉传自己的 close，写盘中由 close 自己忽略）
 */
export function useDialog(panel: { readonly current: HTMLElement | null }, onEscape: () => void): void {
  const esc = useRef(onEscape);
  esc.current = onEscape;

  useEffect(() => {
    const token = {};
    stack.push(token);
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    panel.current?.focus({ preventScroll: true });

    const onKey = (e: KeyboardEvent) => {
      if (stack[stack.length - 1] !== token) return;
      const root = panel.current;
      if (!root) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        esc.current();
        return;
      }
      if (e.key !== 'Tab') return;
      const items = Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
        (el) => el.getClientRects().length > 0 && !el.closest('[inert]'),
      );
      if (!items.length) {
        e.preventDefault();
        root.focus({ preventScroll: true });
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const cur = document.activeElement;
      if (!cur || !root.contains(cur)) {
        e.preventDefault();
        (e.shiftKey ? last : first).focus();
      } else if (e.shiftKey && (cur === first || cur === root)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && cur === last) {
        e.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      const i = stack.indexOf(token);
      if (i >= 0) stack.splice(i, 1);
      if (opener && opener.isConnected) opener.focus({ preventScroll: true });
    };
  }, [panel]);
}
