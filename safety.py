# -*- coding: utf-8 -*-
"""安全边界小工具：静态路径、Range、缓存上限、上传配额。

这些函数都是纯函数，不依赖 app.py 的全局单例与网络副作用，
所以可以单独做单元测试（tests/test_regressions.py）。
"""
import os

MIN_CACHE = 256 * 1024 * 1024
AUTO_CACHE_FLOOR = 2 * 1024 * 1024 * 1024
AUTO_CACHE_CAP = 20 * 1024 * 1024 * 1024

MAX_UPLOAD = 4 * 1024 * 1024 * 1024
UPLOAD_RESERVE = 512 * 1024 * 1024


class UploadTooLarge(ValueError):
    """上传超过单文件上限。"""


class NoSpace(OSError):
    """磁盘剩余空间不足。"""


def safe_static_path(base_dir, url_path):
    """把 URL 路径解析成 base_dir 内的真实文件；越界/绝对路径一律返回 None。

    Windows 的 os.path.join 遇到 "C:/..." 这类绝对段会丢掉前缀，
    所以不能只靠 replace("..")，必须用 realpath + commonpath 再判一次。
    """
    base = os.path.realpath(base_dir)
    rel = (url_path or "").lstrip("/")
    if not rel or os.path.isabs(rel) or ":" in rel or rel.startswith("\\"):
        return None
    p = os.path.realpath(os.path.join(base, rel))
    try:
        if os.path.commonpath([base, p]) != base:
            return None
    except ValueError:
        return None
    return p if os.path.isfile(p) else None


def cache_limit(free, configured, auto):
    """缓存上限：自动模式取剩余空间一半，但封顶 20 GiB、保底 2 GiB。

    旧实现直接用 free * 0.5：2 TB 的盘会给到约 972 GiB，等于没设上限。
    """
    if auto:
        try:
            return max(AUTO_CACHE_FLOOR, min(int(free * 0.5), AUTO_CACHE_CAP))
        except Exception:
            pass
    try:
        return max(MIN_CACHE, int(configured))
    except Exception:
        return 3 * 1024 * 1024 * 1024


def parse_range(header, size):
    """解析单段 Range，返回 (start, end, is_partial)；非法返回 None。

    支持 `bytes=0-499`、`bytes=500-`、`bytes=-500` 三种写法。
    旧实现不支持最后一种，会错误地把「末尾 500 字节」当成「开头 500 字节」。
    """
    if size <= 0:
        return None
    if not header or not header.startswith("bytes="):
        return 0, size - 1, False
    spec = header[6:].split(",")[0].strip()
    if "-" not in spec:
        return None
    a, _, b = spec.partition("-")
    try:
        if not a:
            n = int(b)
            if n <= 0:
                return None
            start, end = max(0, size - n), size - 1
        else:
            start = int(a)
            end = min(size - 1, int(b)) if b else size - 1
    except ValueError:
        return None
    if start < 0 or start >= size or start > end:
        return None
    return start, end, True


def check_upload(length, free):
    """上传前的大小/磁盘检查；不满足直接抛异常，由 HTTP 层转 413/507。"""
    n = int(length or 0)
    if n <= 0:
        raise ValueError("没有收到文件长度")
    if n > MAX_UPLOAD:
        raise UploadTooLarge("单个文件超过 4GB 上限")
    if free < n + UPLOAD_RESERVE:
        raise NoSpace("磁盘剩余空间不足：需要 %.1f GB，可用 %.1f GB"
                      % ((n + UPLOAD_RESERVE) / 1024 ** 3, free / 1024 ** 3))
