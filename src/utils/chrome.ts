/** macOS 去掉了原生标题栏（壳在 window.__LYNX__.overlay 里告知）：给根元素打标记，样式据此把顶栏顶到窗口上沿、给红绿灯留位置。
 * 全屏时红绿灯隐藏，再打 data-fs 让左侧留白收回。
 * 全屏与否由壳判断（窗口 Resized 时查 is_fullscreen，变了才发 lynx:fullscreen）。不再用 innerWidth >= screen.width 估：
 * 自动隐藏菜单栏时最大化的窗口和屏幕一样大，会被误判成全屏，左侧留白收回去，红绿灯压住 logo。 */
const lynx = (window as unknown as { __LYNX__?: { overlay?: boolean } }).__LYNX__;

if (lynx?.overlay) {
  const root = document.documentElement;
  root.dataset.chrome = 'overlay';
  window.addEventListener('lynx:fullscreen', (e) => {
    root.toggleAttribute('data-fs', (e as CustomEvent<boolean>).detail === true);
  });
}

export {};
