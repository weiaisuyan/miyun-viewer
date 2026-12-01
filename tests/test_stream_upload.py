# -*- coding: utf-8 -*-
"""离线验证流式加密：不联网、不上传，只走本地分块与加解密。"""
import base64
import hashlib
import io
import os
import shutil
import struct
import tempfile
import unittest
import zlib


def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class StreamSpoolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="miyun_spool_")
        os.environ["MIYUN_DATA_DIR"] = cls.tmp
        import app
        cls.app = app

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_spool_roundtrip(self):
        app = self.app
        size = app.UP_BLOCK * 2 + 12345          # 三块，最后一块不足
        raw = os.urandom(size)
        src = os.path.join(self.tmp, "big.bin")
        with open(src, "wb") as f:
            f.write(raw)

        ak = b"k" * 32
        pack = app._spool_encrypted(src, {"1": ak})
        try:
            self.assertEqual(pack["size"], size)
            self.assertEqual(len(pack["metas"]), 3)
            self.assertEqual(sum(m["size"] for m in pack["metas"]), size)
            for m in pack["metas"]:
                self.assertTrue(os.path.isfile(m["enc"]))
                self.assertEqual(os.path.getsize(m["enc"]), m["size"])

            # 密文整体 sha1 与声明一致
            h = hashlib.sha1()
            for m in pack["metas"]:
                with open(m["enc"], "rb") as f:
                    h.update(f.read())
            self.assertEqual(h.hexdigest(), pack["info"]["encryptedSha1"])

            # 用 bag 里的 appKey 解出 recordKey，再解第一块，必须与原文一致
            iv = b64d(pack["info"]["recordIV"])
            wrapped = b64d(pack["info"]["encryptedRecordKey"])
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            rk = AESGCM(ak).decrypt(iv, wrapped[:-4], None)
            self.assertEqual(struct.unpack(">I", wrapped[-4:])[0], zlib.crc32(rk))
            with open(pack["metas"][0]["enc"], "rb") as f:
                enc0 = f.read()
            dec0 = app.aes_ctr(rk, app.calc_block_iv(iv, 0), enc0)
            self.assertEqual(dec0, raw[:app.UP_BLOCK])
        finally:
            shutil.rmtree(pack["spool"], ignore_errors=True)
        self.assertFalse(os.path.exists(pack["spool"]))

    def test_plain_blocks(self):
        app = self.app
        size = app.UP_BLOCK + 7
        raw = os.urandom(size)
        src = os.path.join(self.tmp, "plain.bin")
        with open(src, "wb") as f:
            f.write(raw)
        blocks = list(app._iter_plain_blocks(src))
        self.assertEqual([b["size"] for b in blocks], [app.UP_BLOCK, 7])
        self.assertEqual(b"".join(b["enc"] for b in blocks), raw)

    def test_truncated_upload_rejected(self):
        app = self.app
        os.makedirs(app.UP_TMP, exist_ok=True)
        before = set(os.listdir(app.UP_TMP))
        with self.assertRaises(RuntimeError):
            app.upload_receive("drive", "0", "short.bin", io.BytesIO(b"abc"), 10)
        after = set(os.listdir(app.UP_TMP))
        self.assertEqual(after - before, set())


if __name__ == "__main__":
    unittest.main()
