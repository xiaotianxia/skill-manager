/**
 * 把路径切成「可省略的头部」和「始终保留的尾部」（最后 n 段，含前导 `/`）。
 * 配合 CSS：头部溢出时显示省略号，尾部不动，效果就是中间省略：`/Users/a/…/b/skills`。
 * 不是路径、或整条路径不超过 n 段时返回 null（直接整串展示）。
 */
export function splitPathTail(text: string, n = 2): [string, string] | null {
  if (!text.includes('/')) return null;
  let idx = text.length;
  for (let k = 0; k < n; k++) {
    idx = text.lastIndexOf('/', idx - 1);
    // 头部只剩「~」这样一个字符时不切：否则头部的最小宽度会在「~」和后半段之间撑出一道空隙
    if (idx <= 1) return null;
  }
  return [text.slice(0, idx), text.slice(idx)];
}
