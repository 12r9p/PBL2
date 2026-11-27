#!/usr/bin/env python3
"""MCP stdio bridge for the local Pico simulator HTTP API."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
API_BASE = os.environ.get("PICO_SIMULATOR_API", "http://127.0.0.1:8765").rstrip("/")
USER_AGENT = "OpenAI File Downloader, XaiImageApiFetch/1.0"
TOOLS = [
    {"name": "simulator_status", "description": "実行状態、仮想デバイス設定、実行中プロセスを取得します。", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "simulator_set_device_state", "description": "Wi-Fi、ペアリング、仮想場所、メッセージを設定します。設定は実行中プロセスにも反映します。", "inputSchema": {"type": "object", "properties": {"wifi": {"type": "boolean"}, "paired": {"type": "boolean"}, "location": {"type": "string", "maxLength": 20}, "message": {"type": "string", "maxLength": 72}}}},
    {"name": "simulator_run", "description": "Python ソースと依存ファイルを仮想 Pico で実行します。entry に対応するファイルを files に含めてください。", "inputSchema": {"type": "object", "properties": {"entry": {"type": "string"}, "source": {"type": "string"}, "files": {"type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}, "source": {"type": "string"}}, "required": ["name", "source"]}}}, "required": ["entry", "source"]}},
    {"name": "simulator_stop", "description": "実行中の Pico Python プログラムを停止します。", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "simulator_set_button", "description": "仮想ボタンを押した状態または離した状態に設定します。", "inputSchema": {"type": "object", "properties": {"key": {"type": "string", "enum": ["UP", "DOWN", "LEFT", "RIGHT", "CENTER", "BOOTSEL"]}, "pressed": {"type": "boolean"}}, "required": ["key", "pressed"]}},
    {"name": "simulator_press_button", "description": "仮想ボタンを指定時間押し、離します。", "inputSchema": {"type": "object", "properties": {"key": {"type": "string", "enum": ["UP", "DOWN", "LEFT", "RIGHT", "CENTER", "BOOTSEL"]}, "duration_ms": {"type": "integer", "minimum": 20, "maximum": 5000, "default": 120}}, "required": ["key"]}},
    {"name": "simulator_get_logs", "description": "直近の実行ログを取得します。", "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50}, "level": {"type": "string", "enum": ["all", "info", "error"], "default": "all"}}}},
    {"name": "simulator_screenshot", "description": "現在の電子ペーパー画面を PNG 画像として取得します。", "inputSchema": {"type": "object", "properties": {}}},
]


def api(path: str, payload: dict | None = None):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"User-Agent": USER_AGENT}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = Request(API_BASE + path, data=data, headers=headers)
    try:
        with urlopen(request, timeout=10) as response:
            content_type = response.headers.get("Content-Type", "")
            body = response.read()
            if content_type.startswith("image/"):
                return body
            return json.loads(body.decode("utf-8"))
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("error", str(exc))
        except (ValueError, OSError):
            detail = str(exc)
        raise RuntimeError(detail) from exc
    except URLError as exc:
        raise RuntimeError("シミュレーター API に接続できません: {}".format(exc.reason)) from exc


def ensure_backend() -> None:
    try:
        state = api("/api/state?include_events=0")
        if "status" in state:
            return
    except (RuntimeError, ValueError):
        pass
    server = ROOT / "server.py"
    subprocess.Popen([sys.executable, str(server)], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(60):
        try:
            if "status" in api("/api/state?include_events=0"):
                return
        except (RuntimeError, ValueError):
            time.sleep(0.1)
    raise RuntimeError("シミュレーター Web サーバーを起動できませんでした。8765 番ポートを確認してください。")


def tool_call(name: str, args: dict):
    if name == "simulator_status":
        state = api("/api/state?include_events=0")
        return {key: state[key] for key in ("status", "error", "started_at", "pid", "config", "buttons", "frame_count", "last_frame")}
    if name == "simulator_set_device_state":
        config = api("/api/config", args)
        return config.get("config", config)
    if name == "simulator_run":
        entry = Path(str(args.get("entry", "main.py"))).name
        files = [item for item in (args.get("files") or []) if item.get("name") != entry]
        files.insert(0, {"name": entry, "source": str(args.get("source", ""))})
        result = api("/api/run", {"entry": entry, "files": files})
        return {"started": bool(result.get("ok")), "entry": entry}
    if name == "simulator_stop":
        return api("/api/stop", {})
    if name == "simulator_set_button":
        return api("/api/button", {"key": args["key"], "pressed": bool(args["pressed"])})
    if name == "simulator_press_button":
        key = args["key"]
        duration = max(20, min(5000, int(args.get("duration_ms", 120))))
        api("/api/button", {"key": key, "pressed": True})
        try:
            time.sleep(duration / 1000)
        finally:
            api("/api/button", {"key": key, "pressed": False})
        return {"key": key, "pressed_ms": duration}
    if name == "simulator_get_logs":
        limit = max(1, min(200, int(args.get("limit", 50))))
        level = args.get("level", "all")
        state = api("/api/state?include_events=0")
        logs = state.get("logs", [])
        if level != "all":
            logs = [item for item in logs if item.get("level") == level]
        return logs[-limit:]
    if name == "simulator_screenshot":
        return api("/api/screenshot")
    raise ValueError("不明な MCP tool: " + name)


def _response(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id, code: int, message: str):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle(message: dict):
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") or {}
    if method == "notifications/initialized" or method == "notifications/cancelled":
        return None
    if method == "initialize":
        return _response(request_id, {"protocolVersion": params.get("protocolVersion", "2025-03-26"), "capabilities": {"tools": {}}, "serverInfo": {"name": "pico-epaper-simulator", "version": "1.0.0"}, "instructions": "Pico e-Paper simulator control. Use simulator_status and simulator_screenshot to inspect the current device."})
    if method == "ping":
        return _response(request_id, {})
    if method == "tools/list":
        return _response(request_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        try:
            result = tool_call(name, args)
            if name == "simulator_screenshot":
                return _response(request_id, {"content": [{"type": "image", "data": base64.b64encode(result).decode("ascii"), "mimeType": "image/png"}], "isError": False})
            return _response(request_id, {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "structuredContent": result, "isError": False})
        except Exception as exc:
            return _response(request_id, {"content": [{"type": "text", "text": str(exc)}], "isError": True})
    if request_id is None:
        return None
    if method in ("shutdown", "exit"):
        return _response(request_id, {})
    return _error(request_id, -32601, "Method not found: " + str(method))


def read_message(stream):
    first = stream.readline()
    while first in (b"\r\n", b"\n"):
        first = stream.readline()
    if not first:
        return None
    if first.lower().startswith(b"content-length:"):
        try:
            length = int(first.split(b":", 1)[1].strip())
        except ValueError:
            return None
        while True:
            header = stream.readline()
            if not header or header in (b"\r\n", b"\n"):
                break
        body = stream.read(length)
        return json.loads(body.decode("utf-8"))
    return json.loads(first.decode("utf-8"))


def write_message(stream, message: dict) -> None:
    stream.write((json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
    stream.flush()


def main() -> None:
    ensure_backend()
    source, destination = sys.stdin.buffer, sys.stdout.buffer
    while True:
        try:
            message = read_message(source)
        except (ValueError, UnicodeDecodeError):
            continue
        if message is None:
            return
        if isinstance(message, list):
            responses = [response for item in message if isinstance(item, dict) if (response := handle(item)) is not None]
            if responses:
                write_message(destination, responses)
        elif isinstance(message, dict):
            response = handle(message)
            if response is not None:
                write_message(destination, response)
            if message.get("method") in ("shutdown", "exit"):
                return


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        pass
