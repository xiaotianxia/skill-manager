import '@fontsource-variable/bricolage-grotesque';
import '@fontsource-variable/dm-sans';
import '@fontsource/dm-mono/400.css';
import '@fontsource/dm-mono/500.css';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { ToastProvider } from './components/common/Toast';
import { I18nProvider } from './i18n/I18nProvider';
import './styles/app.css';
import './utils/chrome';

// 生产环境禁用浏览器（Edge WebView2 / WebKit）自带的行为；开发环境（vite dev / tauri dev）保留，方便调试
if (!import.meta.env.DEV) {
  const stop = (e: Event) => e.preventDefault();
  document.addEventListener('contextmenu', stop);
  // 把文件拖进窗口会让 webview 跳去打开它
  document.addEventListener('dragstart', stop);
  document.addEventListener('dragover', stop);
  document.addEventListener('drop', stop);
  // Ctrl+滚轮、触控板捏合缩放
  document.addEventListener('wheel', (e) => e.ctrlKey && e.preventDefault(), { passive: false });
  document.addEventListener('gesturestart', stop);
  const BLOCK_CTRL = new Set(['r', 'p', 'f', 'g', 's', 'u', 'o', 'l', 'd', 'j', 'h', '+', '=', '-', '_', '0']);
  document.addEventListener(
    'keydown',
    (e) => {
      const k = e.key.toLowerCase();
      const mod = e.ctrlKey || e.metaKey;
      const block =
        k === 'f5' || k === 'f12' || k === 'f3' || k === 'f7' || k === 'f11' ||
        (mod && e.shiftKey && ['i', 'j', 'c', 'r', 'p', 'n', 's'].includes(k)) ||
        (mod && BLOCK_CTRL.has(k)) ||
        (e.altKey && (k === 'arrowleft' || k === 'arrowright' || k === 'home'));
      if (block) e.preventDefault();
    },
    true,
  );
}

const root = document.getElementById('root');
if (!root) throw new Error('缺少 #root 挂载点');

createRoot(root).render(
  <StrictMode>
    <I18nProvider>
      <ToastProvider>
        <App />
      </ToastProvider>
    </I18nProvider>
  </StrictMode>,
);
