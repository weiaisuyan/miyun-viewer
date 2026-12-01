# -*- coding: utf-8 -*-
"""真实 HTTP 冒烟：用隔离数据目录启动后端，验证鉴权/路径/上传上限。

不会读写真实 session.dat，也不会向小米云写入任何东西。
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, "python", "python.exe")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main():
    port = free_port()
    data_dir = tempfile.mkdtemp(prefix="miyun_smoke_")
    env = dict(os.environ)
    env["MIYUN_UI_DIR"] = os.path.join(ROOT, "ui")
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        [PY, os.path.join(ROOT, "app.py"), "--headless", "--port", str(port),
         "--data-dir", data_dir],
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace")
    base = "http://127.0.0.1:%d" % port
    try:
        ready = False
        deadline = time.time() + 40
        while time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                continue
            if line.startswith("READY"):
                ready = True
                break
        assert ready, "后端没有在 40 秒内 READY"

        anon = requests.Session()
        r = anon.get(base + "/api/status", timeout=5)
        print("匿名 /api/status ->", r.status_code)
        assert r.status_code == 401, r.text

        # DNS rebinding：Host 不是回环地址必须 403（连首页都不给）
        r = requests.get(base + "/", headers={"Host": "evil.example.com"}, timeout=5)
        print("伪造 Host ->", r.status_code)
        assert r.status_code == 403, r.text

        s = requests.Session()
        r = s.get(base + "/", timeout=5)
        print("首页 ->", r.status_code, "cookie=", "miyun_tk" in s.cookies,
              "csp=", bool(r.headers.get("Content-Security-Policy")))
        assert r.status_code == 200 and "miyun_tk" in s.cookies
        assert r.headers.get("Content-Security-Policy")

        r = s.get(base + "/api/status", timeout=5)
        j = r.json()
        print("带票 /api/status ->", r.status_code, "device_login=", j.get("device_login"))
        assert r.status_code == 200
        assert j.get("device_login") is False

        # 绝对路径逃逸：在 ui 外放一个 .js，正常绝不该被读到
        probe_dir = tempfile.mkdtemp(prefix="miyun_outside_")
        probe = os.path.join(probe_dir, "probe.js")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("SECRET_TOKEN_SHOULD_NOT_LEAK")
        escaped = base + "/" + probe.replace("\\", "/")
        r = s.get(escaped, timeout=5)
        print("绝对路径逃逸 ->", r.status_code, "leak=", "SECRET_TOKEN" in r.text)
        assert r.status_code == 404 and "SECRET_TOKEN" not in r.text

        r = s.post(base + "/api/cache_clear", timeout=5)
        print("清缓存（无票会话以外的写接口）->", r.status_code)

        # 服务端必须在读 body 之前就用 Content-Length 拒绝。
        # 未登录时接口会先返回 401（鉴权优先，这是正确顺序），
        # 413 的判定逻辑由单测 check_upload 覆盖。
        r = s.put(base + "/api/upload_raw?kind=drive&target=0&name=x.bin",
                  data=b"x" * 16,
                  headers={"Content-Length": str(5 * 1024 ** 3)}, timeout=10)
        print("5GB 上传声明 ->", r.status_code, r.text[:120])
        if j.get("login"):
            assert r.status_code in (413, 507), r.text
        else:
            assert r.status_code == 401, r.text

        print("SMOKE_OK")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        print("--- 后端日志尾部 ---")
        try:
            print(proc.stdout.read()[-1500:])
        except Exception:
            pass


if __name__ == "__main__":
    main()
