"""Start the Windows reader on demand and retain its loopback address across restarts."""
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import re
import secrets
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
import webbrowser


def launch(host_type, cache, vault, open_browser):
    prefix = "launcher-" + hashlib.sha256(os.fsencode(vault)).hexdigest()[:12]
    state = cache / (prefix + ".json")
    try:
        with (cache / (prefix + ".lock")).open("a+b") as lock:
            lock.seek(0, os.SEEK_END)
            if not lock.tell():
                lock.write(b"0")
                lock.flush()
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                # A concurrent double-click may arrive before the first process binds.
                for _ in range(50):
                    if state.exists():
                        port, key = read_state(state)
                        origin = f"http://127.0.0.1:{port}"
                        try:
                            with build_opener(ProxyHandler({})).open(origin + "/", timeout=.5) as reply:
                                if reply.headers.get("X-Agentero-Reader") == hashlib.sha256(key.encode()).hexdigest():
                                    return show(origin + "/" + key + "/", open_browser)
                        except (URLError, OSError):
                            pass
                    time.sleep(.1)
                raise RuntimeError("阅读器正在启动，请稍后再打开。")

            if state.exists():
                port, key = read_state(state)
                host = host_type(port=port, key=key)
            else:
                key = secrets.token_urlsafe(32)
                try:
                    host = host_type(port=18766, key=key)
                except OSError as exc:
                    if getattr(exc,"winerror",None) != 10048:
                        raise
                    host = host_type(port=0, key=key)
                tmp = state.with_suffix(".tmp")
                tmp.write_text(json.dumps([host.http.server_port,key]),encoding="utf-8")
                tmp.replace(state)
            show(host.url(), open_browser)
            host.http_thread.join()
    except Exception as exc:
        if not open_browser:
            raise
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, str(exc), "Agentero 文献阅读器", 0x10)


def read_state(path: Path):
    port, key = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(port,int) or not 0 < port <= 65535 or not re.fullmatch(r"[A-Za-z0-9_-]{43}",key):
        raise ValueError("阅读器的本机地址配置无效。")
    return port, key


def show(url, open_browser):
    if open_browser:
        webbrowser.open_new_tab(url)
    else:
        print(url, flush=True)
