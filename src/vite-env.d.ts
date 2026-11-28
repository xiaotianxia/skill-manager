/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** 浏览器里单独调试前端时，手动指定引擎地址 */
  readonly VITE_LYNX_API?: string;
  readonly VITE_LYNX_TOKEN?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
