# -*- coding: utf-8 -*-
"""真实数据目录的只读渲染检查：验证登录态 + 新鉴权不会挡正常页面。

只读：不调用任何写接口，不上传/删除。验证完立即结束后端进程。
"""
import os
import re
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
    env = dict(os.environ)
    env["MIYUN_UI_DIR"] = os.path.join(ROOT, "ui")
    env["PYTHONIOENCODING"] = "utf-8"
    log_path = os.path.join(tempfile.mkdtemp(prefix="miyun_live_"), "backend.out")
    log = open(log_path, "w+", encoding="utf-8")
    proc = subprocess.Popen([PY, os.path.join(ROOT, "app.py"), "--headless",
                             "--port", str(port), "--data-dir", ROOT],
                            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        deadline = time.time() + 45
        while time.time() < deadline:
            log.flush()
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                if "READY" in f.read():
                    break
            time.sleep(0.4)
        else:
            raise RuntimeError("后端没有 READY")

        # 等登录校验跑完（最多 25 秒）
        for _ in range(50):
            log.flush()
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                txt = f.read()
            if "登录就绪" in txt or "改为扫码" in txt:
                break
            time.sleep(0.5)

        profile = tempfile.mkdtemp(prefix="edge_live_")
        out = subprocess.run(
            [EDGE, "--headless=new", "--disable-gpu", "--no-first-run",
             "--user-data-dir=" + profile, "--virtual-time-budget=12000",
             "--dump-dom", "http://127.0.0.1:%d/" % port],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=150)
        dom = out.stdout or ""
        open(os.path.join(ROOT, "tests", "live_dom.html"), "w", encoding="utf-8").write(dom)

        # 登录页是否可见：lgWrap 的 display 由脚本控制，dump-dom 保留内联样式
        login_visible = bool(re.search(r'id="lgWrap"[^>]*style="[^"]*display:\s*block', dom))
        me = re.search(r'id="meName"[^>]*>(.*?)<', dom, re.S)
        print("登录页可见:", login_visible)
        print("meName:", (me.group(1).strip() if me else "(无)")[:40])
        print("DOM 长度:", len(dom))
        checks = {
            "没有停在登录页": not login_visible,
            "左下角有账号": bool(me and me.group(1).strip()),
            "相册导航在": 'data-tab="gallery"' in dom,
            "代办导航在": 'data-tab="todo"' in dom,
        }
        for k, v in checks.items():
            print(("PASS " if v else "FAIL ") + k)
        if not all(checks.values()):
            raise SystemExit(1)
        print("LIVE_RENDER_OK")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.flush()
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            print("--- 后端日志尾部 ---")
            print(f.read()[-1500:])


if __name__ == "__main__":
    main()
