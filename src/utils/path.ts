/** /Users/me/...、/home/me/...、C:\Users\me\... 缩成 ~/...，其余原样返回 */
export function shortHome(p: string): string {
  const m = /^(?:\/Users\/[^/]+|\/home\/[^/]+|[A-Za-z]:\\Users\\[^\\]+)(?=[\\/]|$)/.exec(p);
  return m ? `~${p.slice(m[0].length)}` : p;
}

/** 路径太长时在中间用省略号：头（在哪个目录）和尾（哪个 skill）都保留 */
export function midEllipsis(p: string, max = 46): string {
  if (p.length <= max) return p;
  const keep = max - 1;
  const head = Math.ceil(keep * 0.45);
  return `${p.slice(0, head)}…${p.slice(p.length - (keep - head))}`;
}
