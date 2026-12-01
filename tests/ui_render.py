# -*- coding: utf-8 -*-
"""用 Edge headless 真渲染一次首页：确认脚本没在启动时崩、关键节点在。

不需要登录；后端用临时数据目录，不碰真实 session。
"""
import os
import socket
import subprocess
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, "python", "python.exe")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main():
    port = free_port()
    data_dir = tempfile.mkdtemp(prefix="miyun_ui_")
    env = dict(os.environ)
    env["MIYUN_UI_DIR"] = os.path.join(ROOT, "ui")
    env["PYTHONIOENCODING"] = "utf-8"
    log = open(os.path.join(data_dir, "backend.out"), "w+", encoding="utf-8")
    proc = subprocess.Popen([PY, os.path.join(ROOT, "app.py"), "--headless",
                             "--port", str(port), "--data-dir", data_dir],
                            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        deadline = time.time() + 40
        while time.time() < deadline:
            log.flush()
            with open(log.name, "r", encoding="utf-8", errors="replace") as f:
                if "READY" in f.read():
                    break
            time.sleep(0.4)
        else:
            raise RuntimeError("后端没有 READY")

        profile = tempfile.mkdtemp(prefix="edge_prof_")
        out = subprocess.run(
            [EDGE, "--headless=new", "--disable-gpu", "--no-first-run",
             "--user-data-dir=" + profile, "--virtual-time-budget=9000",
             "--dump-dom", "http://127.0.0.1:%d/" % port],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120)
        dom = out.stdout or ""
        checks = {
            "页面有品牌名": "小米云" in dom,
            "登录按钮在": 'id="lgDevice"' in dom,
            "扫码按钮在": 'id="lgToQr"' in dom,
            "搜索框在": 'id="searchInp"' in dom,
            "本次新增长列表样式": "content-visibility:auto" in dom,
            "没有明显脚本崩溃标记": "SyntaxError" not in dom and "Uncaught" not in dom,
        }
        for k, v in checks.items():
            print(("PASS " if v else "FAIL ") + k)
        print("DOM 长度", len(dom), "edge_rc", out.returncode)
        if not all(checks.values()):
            print(dom[:2000])
            raise SystemExit(1)
        print("UI_RENDER_OK")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.flush()
        with open(log.name, "r", encoding="utf-8", errors="replace") as f:
            print("--- 后端日志尾部 ---")
            print(f.read()[-1200:])


if __name__ == "__main__":
    main()
