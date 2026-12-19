"""Local image review service. Start with python run.py."""
from __future__ import annotations

import argparse
import os
import socket
import threading
import sys
import webbrowser
from pathlib import Path

import uvicorn

from app.api import create_app
from app.vision import ROOT, WEIGHTS


def prevent_external_calls(action, args):
    """Deny outgoing TCP/UDP and host resolution in the analysis process."""
    if action in ("socket.connect", "socket.sendto", "socket.getaddrinfo"):
        target = args[1] if action != "socket.getaddrinfo" else args[0]
        host = target[0] if isinstance(target, tuple) and target else target
        if host not in ("127.0.0.1", "localhost", "::1", None):
            raise PermissionError("本地工作台不允许连接外部主机")


def loopback(port):
    for attempt in (port, 0):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", attempt))
            sock.listen(48)
            sock.setblocking(False)
            return sock
        except OSError:
            sock.close()
    raise RuntimeError("找不到可用的本机端口")


def serve():
    parser = argparse.ArgumentParser(description="T01 08 本机图片复核台")
    parser.add_argument("--port", type=int, default=8008)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "private")
    parser.add_argument("--weights", type=Path, default=WEIGHTS)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口无效")
    sys.addaudithook(prevent_external_calls)
    application = create_app(args.data_dir, args.weights)
    with loopback(args.port) as sock:
        port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}/"
        print("\n  T01 · 08    遮面与包裹提示    本机离线工作台")
        print(f"  {url}")
        print("  仅供导师席私下复核。服务默认关闭提示。按 Ctrl+C 停止。\n", flush=True)
        if not args.no_browser:
            timer = threading.Timer(1.0, webbrowser.open, args=[url])
            timer.daemon = True
            timer.start()
        config = uvicorn.Config(application, host="127.0.0.1", port=port, access_log=False,
                                log_level="warning", server_header=False, proxy_headers=False,
                                workers=1, timeout_keep_alive=5)
        uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    serve()
