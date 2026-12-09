/** macOS 去掉了原生标题栏（壳在 window.__LYNX__.overlay 里告知）：给根元素打标记，样式据此把顶栏顶到窗口上沿、给红绿灯留位置。
 * 全屏时红绿灯隐藏，再打 data-fs 让左侧留白收回。 */
const lynx = (window as unknown as { __LYNX__?: { overlay?: boolean } }).__LYNX__;

if (lynx?.overlay) {
  const root = document.documentElement;
  root.dataset.chrome = 'overlay';
  const sync = () => {
    root.toggleAttribute('data-fs', window.innerWidth >= screen.width && window.innerHeight >= screen.height);
  };
  sync();
  window.addEventListener('resize', sync);
}

export {};
