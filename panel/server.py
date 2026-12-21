"""PandaLab local launcher. In-memory calculation with a persistent local file list."""
from __future__ import annotations

import copy
import gzip
import io
import json
import logging
import multiprocessing as mp
import os
from pathlib import Path
import pickle
import secrets
import subprocess
import sys
import threading
import time
import traceback
import webbrowser

from flask import Flask, Response, request, send_file
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
os.environ.setdefault("MPLBACKEND", "Agg")
MUTATIONS = {"load", "switch_sheet", "undo", "reset", "apply", "demo", "clear_second", "open_file"}
FILE_ACTIONS = {"files", "save_file", "rename_file", "delete_file"}


def failure(exc):
    frames = traceback.extract_tb(exc.__traceback__)
    line = getattr(exc, "lineno", None) or next(
        (f.lineno for f in reversed(frames) if f.filename == "<panel>"), None)
    return {"error": f"{type(exc).__name__}: {exc}", "line": line,
            "trace": "".join(traceback.format_exception(exc))[-10000:]}


def compute(pipe, snapshot):
    import pandas as pd
    from engine import Engine
    from files import FileManager, data_directory
    from catalog import recipes
    from library import library
    from packages import package_info, package_catalog

    engine = pickle.loads(snapshot) if snapshot else Engine()
    files = FileManager(data_directory())
    while True:
        try:
            op, args = pipe.recv()
        except (EOFError, OSError):
            break
        previous = engine
        try:
            checkpoint = None
            if op in MUTATIONS or op == "init":
                if op == "demo":
                    engine = Engine()
                elif op != "init":
                    engine = copy.copy(engine)
                    if op == "load":
                        files.import_source(engine, **args)
                    elif op == "open_file":
                        files.open(engine, **args)
                    else:
                        getattr(engine, op)(**args)
                if op in MUTATIONS:
                    checkpoint = pickle.dumps(engine, protocol=5)
                df = engine.df
                data = dict(name=engine.name, name2=engine.name2, sheets=engine.sheets,
                            sheet=engine.sheet, canUndo=engine.can_undo,
                            size=list(df.shape), size2=list(engine.df2.shape) if engine.df2 is not None else None,
                            fields=list(map(str, df.columns)), version=pd.__version__,
                            recipes=recipes(df, engine.df2), packages=package_info(), **files.state(engine))
            elif op in FILE_ACTIONS:
                data = files.edit(engine, op, args)
            elif op == "library":
                data = library(engine.df, engine.df2)
            elif op == "package":
                data = package_catalog(args["package"], engine.df, engine.df2)
            elif op == "export":
                data = engine.export(args["format"])
            elif op in ("page", "run"):
                data = getattr(engine, op)(**args)
            else:
                raise ValueError("未知操作")
            if op != "export":
                data = json.dumps(data, ensure_ascii=False, allow_nan=False,
                                  separators=(",", ":"), default=str).encode("utf8", "replace")
            pipe.send((data, checkpoint))
        except BaseException as exc:
            engine = previous
            pipe.send((failure(exc), None))


class Kernel:
    """Keep a checkpoint after each data change. Cancelling Python discards previews only."""
    def __init__(self):
        self.lock = threading.Lock()
        self.mutex = threading.Lock()
        self.process = self.pipe = self.snapshot = None
        self.running = False

    def stop(self, closing=False):
        with self.mutex:
            if self.process and (closing or self.running):
                self.process.terminate()
                self.process.join(2)
                self.process = None
                return True
            return False

    def call(self, op, args):
        with self.lock:
            with self.mutex:
                if not self.process or not self.process.is_alive():
                    if self.pipe:
                        self.pipe.close()
                    self.pipe, child = mp.Pipe()
                    self.process = mp.Process(target=compute, args=(child, self.snapshot), daemon=True)
                    self.process.start()
                    child.close()
                self.running = op == "run"
                current = self.process
            try:
                self.pipe.send((op, args))
                result, snapshot = self.pipe.recv()
                if snapshot is not None:
                    self.snapshot = snapshot
                if current is self.process:
                    return result
            except (OSError, EOFError):
                if current is self.process:
                    return {"error": "计算进程已退出。重新运行即可从最近一次应用的数据恢复。"}
            finally:
                self.running = False
            return {"error": "已停止运行，数据保持不变。"}


def create_app(kernel, token):
    app = Flask(__name__, static_folder=str(ROOT / "static"))
    app.config.update(MAX_CONTENT_LENGTH=256 * 1024 * 1024)
    app.last_seen = time.monotonic()

    @app.before_request
    def protect():
        if request.host != f"127.0.0.1:{request.environ['SERVER_PORT']}":
            return "Invalid host", 403
        if request.method == "POST":
            if (request.headers.get("Origin") != request.host_url.rstrip("/")
                or not secrets.compare_digest(request.headers.get("X-PandaLab", "").encode(), token.encode())):
                return {"error": "连接凭据已失效，请重新启动 PandaLab。"}, 403
            app.last_seen = time.monotonic()

    @app.after_request
    def headers(response):
        response.headers.update({
            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
            "Cache-Control": "no-store" if request.method == "POST" else "no-cache"})
        return response

    @app.get("/")
    def index():
        return send_file(ROOT / "index.html")

    @app.errorhandler(413)
    def large(_):
        return {"error": "文件过大。请使用小于 256 MB 的文件，或在代码区用 pandas 读取本地路径。"}, 413

    @app.post("/api/<op>")
    def api(op):
        if op == "ping":
            return {"ok": True}
        if op == "stop":
            return {"stopped": kernel.stop()}
        if op not in MUTATIONS | FILE_ACTIONS | {"init", "library", "package", "page", "run", "export"}:
            return {"error": "未知操作"}, 404
        if op == "load":
            upload = request.files["file"]
            args = dict(filename=Path(upload.filename).name, data=upload.read(),
                        second=request.form.get("second") == "1")
        else:
            args = request.get_json() or {}
        result = kernel.call(op, args)
        if isinstance(result, dict):
            return result, 400
        if op == "export":
            return send_file(io.BytesIO(result), as_attachment=True,
                             download_name="result." + args["format"], mimetype="application/octet-stream")
        response = Response(result, mimetype="application/json")
        if len(result) > 30000 and "gzip" in request.accept_encodings:
            response.set_data(gzip.compress(result, compresslevel=2))
            response.headers["Content-Encoding"] = "gzip"
        return response

    return app


def open_window(url):
    if os.name == "nt":
        for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            edge = Path(os.environ.get(var, "")) / "Microsoft/Edge/Application/msedge.exe"
            if edge.is_file():
                subprocess.Popen([str(edge), "--app=" + url, "--window-size=1370,900"])
                return
    webbrowser.open(url)


def main():
    token = secrets.token_urlsafe(32)
    kernel = Kernel()
    app = create_app(kernel, token)
    logging.getLogger("werkzeug").disabled = True
    server = make_server("127.0.0.1", 0, app, threaded=True)
    server.timeout = 2
    url = f"http://127.0.0.1:{server.server_port}/#{token}"
    if sys.stdout:
        print(url, flush=True)
    if "--no-window" not in sys.argv:
        open_window(url)
    try:
        while time.monotonic() - app.last_seen < 300 or kernel.lock.locked():
            server.handle_request()
    finally:
        kernel.stop(closing=True)
        server.server_close()


if __name__ == "__main__":
    mp.freeze_support()
    os.chdir(ROOT.parent)
    try:
        main()
    except Exception:
        if sys.stderr:
            raise
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, traceback.format_exc(), "PandaLab 启动失败", 16)
