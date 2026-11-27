#!/usr/bin/env python3
"""Standalone local web host for the Pico source simulator."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent
RUNNER = ROOT / "runner.py"
HOST = "127.0.0.1"
PORT = int(os.environ.get("PICO_SIMULATOR_PORT", "8765"))
LOCK = threading.RLock()
SESSION: dict = {
    "process": None,
    "events": [],
    "logs": [],
    "started_at": None,
    "status": "stopped",
    "error": None,
    "workdir": None,
}


def add_log(text: str, level: str = "info") -> None:
    with LOCK:
        SESSION["logs"].append({"at": time.strftime("%H:%M:%S"), "level": level, "text": text[:2000]})
        SESSION["logs"] = SESSION["logs"][-200:]


def read_output(process: subprocess.Popen, workdir: str) -> None:
    assert process.stdout is not None
    try:
        for line in process.stdout:
            line = line.rstrip("\r\n")
            if line.startswith("@@SIM "):
                try:
                    event = json.loads(line[6:])
                    with LOCK:
                        if event.get("type") == "frame":
                            SESSION["events"].append(event)
                            SESSION["events"] = SESSION["events"][-120:]
                        elif event.get("type") == "log":
                            SESSION["logs"].append({"at": time.strftime("%H:%M:%S"), "level": event.get("level", "info"), "text": str(event.get("text", ""))[:2000]})
                            SESSION["logs"] = SESSION["logs"][-200:]
                except (ValueError, TypeError):
                    add_log("シミュレーターから不正なイベントを受信しました。", "error")
            elif line:
                add_log(line)
    finally:
        code = process.wait()
        with LOCK:
            if SESSION["process"] is process:
                SESSION["process"] = None
                SESSION["status"] = "stopped" if code == 0 else "error"
                if code != 0:
                    SESSION["error"] = "Python が終了コード {} で停止しました。".format(code)
                    SESSION["logs"].append({"at": time.strftime("%H:%M:%S"), "level": "error", "text": SESSION["error"]})
                SESSION["workdir"] = None
        try:
            import shutil
            shutil.rmtree(workdir, ignore_errors=True)
        except OSError:
            pass


def stop_current() -> None:
    with LOCK:
        process = SESSION.get("process")
        SESSION["process"] = None
        SESSION["status"] = "stopped"
        SESSION["workdir"] = None
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1.5)


def start_run(payload: dict) -> None:
    files = payload.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("Python ファイルを選択してください。")
    if len(files) > 20:
        raise ValueError("一度に読み込める Python ファイルは20個までです。")
    normalized: dict[str, str] = {}
    total = 0
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not isinstance(item.get("source"), str):
            raise ValueError("Python ファイルの形式が不正です。")
        name = Path(item["name"]).name
        if not name.endswith(".py") or name in ("runner.py", "server.py"):
            raise ValueError(".py ファイルだけ読み込めます。")
        total += len(item["source"].encode("utf-8"))
        normalized[name] = item["source"]
    if total > 1_000_000:
        raise ValueError("読み込めるソースコードは合計1MBまでです。")
    entry = Path(str(payload.get("entry") or next(iter(normalized)))).name
    if entry not in normalized:
        raise ValueError("実行するファイルが見つかりません。")
    config = payload.get("config") if isinstance(payload.get("config"), dict) else {}
    with LOCK:
        if SESSION.get("process") and SESSION["process"].poll() is None:
            raise ValueError("実行中です。先に停止してください。")
    workdir = tempfile.mkdtemp(prefix="pico-simulator-")
    workpath = Path(workdir)
    for name, source in normalized.items():
        (workpath / name).write_text(source, encoding="utf-8")
    (workpath / "simulator_config.json").write_text(json.dumps({
        "wifi": bool(config.get("wifi", False)),
        "paired": bool(config.get("paired", False)),
        "message": str(config.get("message", "シミュレーターからのテストメッセージ"))[:72],
        "location": str(config.get("location", "仮想教室"))[:20],
    }, ensure_ascii=False), encoding="utf-8")
    if config.get("wifi") and config.get("paired"):
        (workpath / "device_token.txt").write_text("simulated-device-token", encoding="utf-8")
    try:
        process = subprocess.Popen(
            [sys.executable, "-I", str(RUNNER), str(workpath), entry],
            cwd=workdir,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
    except OSError:
        import shutil
        shutil.rmtree(workdir, ignore_errors=True)
        raise
    with LOCK:
        SESSION.update({"process": process, "events": [], "logs": [], "started_at": time.time(), "status": "running", "error": None, "workdir": workdir})
    add_log("{} を仮想ハードウェアで実行しています。".format(entry))
    threading.Thread(target=read_output, args=(process, workdir), daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    server_version = "PicoSimulator/0.1"

    def log_message(self, fmt: str, *args) -> None:
        return

    def send_json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("リクエストサイズが不正です。")
        if length <= 0 or length > 1_100_000:
            raise ValueError("リクエストサイズは1MB以下にしてください。")
        value = json.loads(self.rfile.read(length))
        if not isinstance(value, dict):
            raise ValueError("JSON オブジェクトを指定してください。")
        return value

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/state":
            with LOCK:
                proc = SESSION.get("process")
                self.send_json({"status": SESSION["status"], "error": SESSION["error"], "started_at": SESSION["started_at"], "events": SESSION["events"], "logs": SESSION["logs"], "pid": proc.pid if proc else None})
            return
        if path in ("/", "/index.html"):
            body = (ROOT / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/api/run":
                start_run(self.read_json())
                self.send_json({"ok": True})
                return
            if path == "/api/stop":
                stop_current()
                self.send_json({"ok": True})
                return
            if path == "/api/button":
                payload = self.read_json()
                key = str(payload.get("key", ""))
                if key not in ("UP", "DOWN", "LEFT", "RIGHT", "CENTER", "BOOTSEL"):
                    raise ValueError("不明なボタンです。")
                with LOCK:
                    process = SESSION.get("process")
                    if not process or process.poll() is not None or process.stdin is None:
                        raise ValueError("Python を実行してからボタンを押してください。")
                    pressed = bool(payload.get("pressed"))
                    process.stdin.write(json.dumps({"type": "button", "key": key, "pressed": pressed}) + "\n")
                    process.stdin.flush()
                if pressed:
                    add_log("仮想ボタン {} を押しました。".format(key))
                self.send_json({"ok": True})
                return
            raise ValueError("API が見つかりません。")
        except (ValueError, json.JSONDecodeError) as exc:
            self.send_json({"error": str(exc)}, 400)
        except BrokenPipeError:
            self.send_json({"error": "Python プロセスはすでに終了しました。"}, 409)


if __name__ == "__main__":
    print("Pico Python Simulator: http://localhost:{}".format(PORT), flush=True)
    print("Python source runs on this computer. Load only code you trust.", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
