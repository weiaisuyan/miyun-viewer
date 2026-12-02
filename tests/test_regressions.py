# -*- coding: utf-8 -*-
"""回归测试：安全边界 + 本次修复的关键约束。

跑法：D:\\程序\\小米云\\python\\python.exe -m unittest discover -s tests -v
不依赖网络、不读写真实登录票。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MIYUN_DATA_DIR", tempfile.mkdtemp(prefix="miyun_test_"))

import safety  # noqa: E402


class SafeStaticPathTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name
        os.makedirs(os.path.join(self.base, "vendor"))
        with open(os.path.join(self.base, "vendor", "app.js"), "w", encoding="utf-8") as f:
            f.write("console.log(1)")

    def tearDown(self):
        self.tmp.cleanup()

    def test_normal_file(self):
        p = safety.safe_static_path(self.base, "/vendor/app.js")
        self.assertIsNotNone(p)
        self.assertTrue(p.endswith("app.js"))

    def test_absolute_windows_path_rejected(self):
        self.assertIsNone(safety.safe_static_path(self.base, "/C:/Windows/Temp/x.js"))

    def test_dotdot_rejected(self):
        self.assertIsNone(safety.safe_static_path(self.base, "/../secret.js"))
        self.assertIsNone(safety.safe_static_path(self.base, "/vendor/../../secret.js"))

    def test_missing_file(self):
        self.assertIsNone(safety.safe_static_path(self.base, "/vendor/none.js"))


class RangeTest(unittest.TestCase):
    def test_no_range(self):
        self.assertEqual(safety.parse_range("", 1000), (0, 999, False))

    def test_prefix(self):
        self.assertEqual(safety.parse_range("bytes=0-499", 1000), (0, 499, True))

    def test_open_ended(self):
        self.assertEqual(safety.parse_range("bytes=500-", 1000), (500, 999, True))

    def test_suffix(self):
        self.assertEqual(safety.parse_range("bytes=-200", 1000), (800, 999, True))

    def test_suffix_larger_than_file(self):
        self.assertEqual(safety.parse_range("bytes=-5000", 1000), (0, 999, True))

    def test_invalid(self):
        self.assertIsNone(safety.parse_range("bytes=1000-", 1000))
        self.assertIsNone(safety.parse_range("bytes=abc-def", 1000))
        self.assertIsNone(safety.parse_range("bytes=0-", 0))
        # 非 bytes 单位的 Range 按规范忽略，返回整段
        self.assertEqual(safety.parse_range("items=0-1", 1000), (0, 999, False))


class CacheLimitTest(unittest.TestCase):
    def test_auto_capped(self):
        two_tb = 2 * 1024 ** 4
        self.assertEqual(safety.cache_limit(two_tb, 3 * 1024 ** 3, True),
                         safety.AUTO_CACHE_CAP)

    def test_auto_floor(self):
        self.assertEqual(safety.cache_limit(1024 ** 3, 3 * 1024 ** 3, True),
                         safety.AUTO_CACHE_FLOOR)

    def test_manual(self):
        self.assertEqual(safety.cache_limit(0, 5 * 1024 ** 3, False), 5 * 1024 ** 3)

    def test_manual_floor(self):
        self.assertEqual(safety.cache_limit(0, 1024, False), safety.MIN_CACHE)


class UploadCheckTest(unittest.TestCase):
    def test_too_large(self):
        with self.assertRaises(safety.UploadTooLarge):
            safety.check_upload(safety.MAX_UPLOAD + 1, 10 ** 12)

    def test_no_space(self):
        with self.assertRaises(safety.NoSpace):
            safety.check_upload(100 * 1024 ** 2, 100 * 1024 ** 2)

    def test_ok(self):
        safety.check_upload(100 * 1024 ** 2, 10 * 1024 ** 3)

    def test_zero(self):
        with self.assertRaises(ValueError):
            safety.check_upload(0, 10 ** 12)


class SourceGuardTest(unittest.TestCase):
    """源码级约束：这些关键字丢了，说明修复被回退。"""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "app.py"), "r", encoding="utf-8") as f:
            cls.app = f.read()
        with open(os.path.join(ROOT, "ui", "index.html"), "r", encoding="utf-8") as f:
            cls.ui = f.read()
        with open(os.path.join(ROOT, "probe.py"), "r", encoding="utf-8") as f:
            cls.probe = f.read()

    def test_bulk_scan_counter(self):
        self.assertNotIn("BULK_SCAN", self.app)
        self.assertIn("def bulk_begin(", self.app)
        self.assertIn("def in_bulk(", self.app)

    def test_streaming_upload(self):
        self.assertIn("def _spool_encrypted(", self.app)
        self.assertIn("def _iter_plain_blocks(", self.app)
        self.assertEqual(self.app.count("def _upload_blocks("), 1)
        self.assertNotIn("blocks[i][\"enc\"]", self.app)

    def test_local_api_token(self):
        self.assertIn("API_TOKEN = secrets.token_urlsafe(32)", self.app)
        self.assertIn("def _authorized(", self.app)
        self.assertIn("Set-Cookie", self.app)
        self.assertIn("SameSite=Strict", self.app)

    def test_static_path_guard(self):
        self.assertIn("safety.safe_static_path", self.app)
        self.assertNotIn('u.path.lstrip("/").replace("..", "")', self.app)

    def test_host_guard(self):
        # 防 DNS rebinding：Host 必须是回环地址
        self.assertIn("def _host_ok(", self.app)
        self.assertIn('"error": "bad host"', self.app)

    def test_device_login_guard(self):
        self.assertIn("if not HAS_WEBVIEW:", self.app)
        self.assertIn("no_webview", self.app)

    def test_range_guard(self):
        self.assertIn("safety.parse_range", self.app)

    def test_probe_no_systemexit(self):
        self.assertNotIn("raise SystemExit(", self.probe)

    def test_post_auth_before_body(self):
        # 无票 POST 不能先把 body 读进内存，否则同机进程可用超大
        # Content-Length 打爆内存；鉴权必须排在 rfile.read 前面。
        block = self.app.split("def do_POST", 1)[1].split("\n    def ", 1)[0]
        self.assertLess(block.index("self._authorized()"),
                        block.index("self.rfile.read(n)"))
        self.assertIn("MAX_JSON_BODY", block)

    def test_frontend_link_guard(self):
        self.assertIn("function safeHref(", self.ui)
        self.assertIn('rel="noopener noreferrer"', self.ui)
        self.assertNotIn('href="${url}"', self.ui)

    def test_frontend_4xx(self):
        self.assertIn("if (!r.ok) throw new Error", self.ui)

    def test_timer_cleanup(self):
        self.assertIn("if(!mine.length){ clearInterval(timer)", self.ui)


class TodoFetchEmptyPagesTest(unittest.TestCase):
    """全量接口会先回空页（hasMore=true），不能把「本页 0 条」当结束。"""

    def setUp(self):
        import app
        self.app = app
        self._api = app.api_get
        self._parse = app._todo_parse
        self._save = app._todo_cache_save
        app._todo_cache_save = lambda: None
        app.TODO_CACHE.update({"at": 0, "items": [], "maxId": None,
                               "maxSort": None, "sync": None})
        app.TODO_RAW.clear()
        self.pages = [
            {"records": [], "hasMore": True, "syncToken": {"watermark": "1"}},
            {"records": [], "hasMore": True, "syncToken": {"watermark": "2"}},
            {"records": [
                {"status": "normal", "id": "r1",
                 "contentJson": {"entity": {"id": 1, "syncId": "s1", "title": "A"}}},
                {"status": "normal", "id": "r2",
                 "contentJson": {"entity": {"id": 2, "syncId": "s2", "title": "B"}}},
            ], "hasMore": False, "syncToken": {"watermark": "3"}},
        ]
        self.calls = []

        def fake_api(path, **params):
            self.calls.append(params)
            idx = min(len(self.calls) - 1, len(self.pages) - 1)
            return {"data": self.pages[idx]}

        app.api_get = fake_api
        app._todo_parse = lambda ent: {
            "title": ent.get("title", ""), "subs": [], "done": False,
            "created": int(ent.get("createTime") or 0), "remind": 0,
            "finished": 0, "mod": 0,
        }

    def tearDown(self):
        self.app.api_get = self._api
        self.app._todo_parse = self._parse
        self.app._todo_cache_save = self._save

    def test_empty_pages_are_skipped(self):
        items = self.app._todo_fetch_all(min_at=0)
        self.assertEqual(2, len(items))
        self.assertEqual(3, len(self.calls), "空页也必须继续翻到 hasMore=false")


class FrontendFreshnessTest(unittest.TestCase):
    """首屏数据新鲜度：带本地缓存的页面必须「先画缓存、再向云端核对」。

    2026-12-02 的 bug：renderTodos 里 has 是在取数之前算的，首屏永远是 false，
    于是 if(has && !force) 里的增量同步永不执行——界面挂着上次会话的磁盘缓存，
    只有切页签 / 点刷新才会变。这里锁住这条约束，别再改回去。
    """

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "ui", "index.html"), "r", encoding="utf-8") as f:
            cls.ui = f.read()

    def test_todo_sync_after_first_paint(self):
        self.assertIn("if(!force) setTimeout(refreshTodosQuiet, 0)", self.ui)
        self.assertNotIn("if(has && !force) setTimeout(refreshTodosQuiet", self.ui)

    def test_sync_note_visible(self):
        # 三个带缓存的页面都要显示「更新于 / 同步中 / 失败重试」
        self.assertIn("function syncNote(kind, at, retry)", self.ui)
        for page in ("/api/todos", "/api/notes?refresh=1", "/api/records"):
            self.assertIn(page, self.ui)
        self.assertIn("syncNote('fail'", self.ui)

    def test_notes_always_recheck(self):
        self.assertIn("api('/api/notes?refresh=1')", self.ui)

    def test_records_report_cache_time(self):
        self.assertIn('REC_CACHE.get("at")', self.app_src())

    @staticmethod
    def app_src():
        with open(os.path.join(ROOT, "app.py"), "r", encoding="utf-8") as f:
            return f.read()


if __name__ == "__main__":
    unittest.main(verbosity=2)
