"""API: 把引擎（scanner/analyzer/fixer）封装成 HTTP JSON API。

供 GUI 前端（Tauri webview）和未来的自动化工具调用。纯标准库实现，零依赖。
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import __version__
from .analyzer import Analyzer
from .fixer import Fixer
from .scanner import scan_sources

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
}


def _default_sources() -> dict[str, str]:
    home = os.path.expanduser("~")
    return {
        "claude-code": os.path.join(home, ".claude", "skills"),
        "alma-user": os.path.join(home, ".config", "alma", "skills"),
    }


def _discover_bundled() -> str | None:
    candidates = [
        "/Applications/Alma.app/Contents/Resources/alma-server/resources/bundled-skills",
    ]
    for c in candidates:
        if os.path.isdir(c):
            return c
    return None


def run_scan(payload: dict[str, Any]) -> dict[str, Any]:
    """执行一次扫描，返回统一结果。payload 可含 sources / include_bundled / dup_threshold。"""
    extra = payload.get("sources") or {}
    extra = {str(k): str(v) for k, v in extra.items()} if isinstance(extra, dict) else {}

    # 传了自定义 sources 就用自定义的，否则用默认目录
    if extra:
        sources = dict(extra)
    else:
        sources = _default_sources()

    if payload.get("include_bundled"):
        bundled = _discover_bundled()
        if bundled:
            sources["bundled"] = bundled

    threshold = float(payload.get("dup_threshold", 0.82))
    skills = scan_sources(sources)
    issues = Analyzer(skills, dup_threshold=threshold).run()
    return {
        "total": len(skills),
        "issue_count": len(issues),
        "issues": [i.to_dict() for i in issues],
        "skills": [s.to_dict() for s in skills],
    }


def run_fix(payload: dict[str, Any]) -> dict[str, Any]:
    """执行修复。payload: {dry_run, version, ...扫描参数}。"""
    scan_result = run_scan(payload)
    # 用扫描结果重建 Skill 对象供 Fixer 使用（这里直接复用扫描结果里的 issues）
    from .models import Issue

    issues = []
    for i in scan_result["issues"]:
        issues.append(Issue(
            rule=i["rule"],
            severity={"critical": 0, "error": 1, "warn": 2, "info": 3}[i["severity"]],
            message=i["message"],
            skills=i["skills"],
            suggestion=i.get("suggestion", ""),
        ))

    # Fixer 需要 Skill 对象列表；重新扫描一次以获得完整对象
    extra = payload.get("sources") or {}
    extra = {str(k): str(v) for k, v in extra.items()} if isinstance(extra, dict) else {}
    if extra:
        sources = dict(extra)
    else:
        sources = _default_sources()
    if payload.get("include_bundled"):
        bundled = _discover_bundled()
        if bundled:
            sources["bundled"] = bundled
    skills = scan_sources(sources)

    fixer = Fixer(skills, issues)
    dry_run = bool(payload.get("dry_run", True))
    version = str(payload.get("version", "0.1.0"))
    results = fixer.apply(version=version, dry_run=dry_run)
    return {
        "dry_run": dry_run,
        "results": [
            {"skill": r.skill_name, "action": r.action, "applied": r.applied, "detail": r.detail}
            for r in results
        ],
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "skill-manager/" + __version__

    def _send(self, code: int, data: Any) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for k, v in CORS_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def do_OPTIONS(self):  # CORS preflight
        self.send_response(204)
        for k, v in CORS_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()

    def do_GET(self):
        if self.path == "/api/health":
            self._send(200, {"ok": True, "version": __version__})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/api/scan":
            try:
                result = run_scan(self._read_json())
                self._send(200, result)
            except Exception as e:
                self._send(500, {"error": str(e)})
        elif self.path == "/api/fix":
            try:
                result = run_fix(self._read_json())
                self._send(200, result)
            except Exception as e:
                self._send(500, {"error": str(e)})
        else:
            self._send(404, {"error": "not found"})

    def log_message(self, fmt, *args):  # 静默日志，避免污染 GUI 侧 stdout
        pass


def serve(port: int = 8765) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"skill-manager API listening on http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    serve(port)
