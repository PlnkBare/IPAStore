#!/usr/bin/env python3
# 第 2 步：提取。读缓存，只碰每应用最新版的 IPA，用分段读取（Range）
# 只取包尾目录、Info.plist 和图标，不整包下载。
# 干三件事：多个 IPA 时读包打分挑正主并锁定包名；补应用真名/最低系统；
# 图标转成普通 PNG 存 icons/<包名>.png，抽过不重抽。
# 用法：python3 tools/extract.py [作者/仓库 ...]（不带参数 = 全部缓存）

import json
import plistlib
import struct
import sys
import urllib.request
import zlib
from pathlib import Path

try:
    import lzfse            # 只为读 Assets.car 的备用图标路径而用
except ImportError:
    lzfse = None

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
ICONS_DIR = ROOT / "icons"
USER_AGENT = "IPAStore-extract/1.0"
TAIL = 256 * 1024


def http_range(url, start, end):
    # 必须写明确起止：写"最后 N 字节"的请求在有些网络下会被拒（501）
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Range": f"bytes={start}-{end}",
    })
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def remote_size(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Range": "bytes=0-0",
    })
    with urllib.request.urlopen(req, timeout=60) as resp:
        cr = resp.headers.get("Content-Range", "")
        return int(cr.rsplit("/", 1)[1])


class RemoteZip:
    """把远程 IPA 当 zip 读：只拉目录和点名要的文件。"""

    def __init__(self, url):
        self.url = url
        self.size = remote_size(url)
        self.entries = {}          # 文件名 -> (压缩方式, 压缩后大小, 数据偏移)
        self._load_directory()

    def _load_directory(self):
        tail_len = min(self.size, TAIL)
        tail = http_range(self.url, self.size - tail_len, self.size - 1)
        pos = tail.rfind(b"PK\x05\x06")     # zip 结尾记录（EOCD）
        if pos < 0:
            raise ValueError("找不到 zip 结尾记录，可能不是 IPA")
        cd_size, cd_offset = struct.unpack_from("<II", tail, pos + 12)
        if cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF:
            # ZIP64：真实的目录大小/位置在 EOCD 前面的 ZIP64 记录里
            loc = pos - 20
            if loc < 0 or tail[loc:loc + 4] != b"PK\x06\x07":
                raise ValueError("ZIP64 定位记录缺失")
            z64_off = struct.unpack_from("<Q", tail, loc + 8)[0]
            z64 = http_range(self.url, z64_off, z64_off + 55)
            cd_size, cd_offset = struct.unpack_from("<QQ", z64, 40)
        if cd_offset >= self.size - tail_len and cd_size <= tail_len:
            cd = tail[cd_offset - (self.size - tail_len):
                      cd_offset - (self.size - tail_len) + cd_size]
        else:
            cd = http_range(self.url, cd_offset, cd_offset + cd_size - 1)
        i = 0
        while i + 46 <= len(cd) and cd[i:i + 4] == b"PK\x01\x02":
            method = struct.unpack_from("<H", cd, i + 10)[0]
            csize = struct.unpack_from("<I", cd, i + 20)[0]
            usize = struct.unpack_from("<I", cd, i + 24)[0]
            name_len, extra_len, comment_len = \
                struct.unpack_from("<HHH", cd, i + 28)
            local_offset = struct.unpack_from("<I", cd, i + 42)[0]
            name = cd[i + 46: i + 46 + name_len].decode("utf-8", "replace")
            if 0xFFFFFFFF in (csize, usize, local_offset):
                # ZIP64：真实数值藏在这个条目的扩展字段（标记 0x0001）里
                extra = cd[i + 46 + name_len: i + 46 + name_len + extra_len]
                j = 0
                while j + 4 <= len(extra):
                    tag, ln = struct.unpack_from("<HH", extra, j)
                    if tag == 0x0001:
                        vals = struct.unpack_from(f"<{ln // 8}Q",
                                                  extra, j + 4)
                        k = 0
                        if usize == 0xFFFFFFFF:
                            usize = vals[k]; k += 1
                        if csize == 0xFFFFFFFF:
                            csize = vals[k]; k += 1
                        if local_offset == 0xFFFFFFFF:
                            local_offset = vals[k]
                        break
                    j += 4 + ln
            self.entries[name] = (method, csize, local_offset)
            i += 46 + name_len + extra_len + comment_len

    def read(self, name):
        method, csize, local_offset = self.entries[name]
        head = http_range(self.url, local_offset, local_offset + 29)
        name_len, extra_len = struct.unpack_from("<HH", head, 26)
        data_start = local_offset + 30 + name_len + extra_len
        raw = http_range(self.url, data_start, data_start + csize - 1)
        if method == 0:
            return raw
        if method == 8:
            return zlib.decompress(raw, -15)
        raise ValueError(f"不支持的压缩方式 {method}")


def cgbi_to_png(data):
    """苹果私有 PNG（CgBI：像素预乘、红蓝互换）转标准 PNG；
    本来就是标准 PNG 的原样返回。"""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return data
    chunks = []
    i = 8
    while i < len(data):
        length, ctype = struct.unpack_from(">I4s", data, i)
        chunks.append((ctype, data[i + 8: i + 8 + length]))
        i += 12 + length
    if not any(t == b"CgBI" for t, _ in chunks):
        return data
    ihdr = next(c for t, c in chunks if t == b"IHDR")
    width, height = struct.unpack_from(">II", ihdr, 0)
    idat = b"".join(c for t, c in chunks if t == b"IDAT")
    try:
        raw = zlib.decompress(idat)
    except zlib.error:
        raw = zlib.decompress(idat, -15)   # 苹果的 IDAT 常是无 zlib 头的裸 deflate
    stride = width * 4
    out = bytearray()
    for y in range(height):
        row = raw[y * (stride + 1) + 1: y * (stride + 1) + 1 + stride]
        out.append(0)
        for x in range(0, stride, 4):
            b, g, r, a = row[x], row[x + 1], row[x + 2], row[x + 3]
            if a == 0:
                out += b"\x00\x00\x00\x00"
            elif a == 255:
                out += bytes((r, g, b, a))
            else:
                out += bytes((min(255, r * 255 // a),
                              min(255, g * 255 // a),
                              min(255, b * 255 // a), a))
    def chunk(ctype, payload):
        c = struct.pack(">I", len(payload)) + ctype + payload
        return c + struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(out), 9)) + chunk(b"IEND", b""))


def _car_renditions(car):
    """列出 Assets.car 里的图像块：(名称, 宽, 高, 格式, 偏移, 长度)。
    Assets.car 是 BOMStore 结构：一张块表指向每个图像块，
    块头里写着名称、尺寸和像素格式。"""
    if len(car) < 28 or car[:8] != b"BOMStore":
        return
    _ver, block_count, table_offset = struct.unpack_from(">III", car, 8)
    if table_offset + 4 + block_count * 8 > len(car):
        return
    for idx in range(block_count):
        offset, length = struct.unpack_from(
            ">II", car, table_offset + 4 + idx * 8)
        if not length or offset + length > len(car):
            continue
        block = car[offset:offset + length]
        if len(block) < 48 or block[:4] != b"ISTC":
            continue
        width, height = struct.unpack_from("<II", block, 12)
        fmt = block[24:28]
        name = block[40:].split(b"\x00", 1)[0].decode("utf-8", "replace")
        yield name, width, height, fmt, offset, length


def _car_pixels(block, width, height, fmt):
    """解出一个图像块的原始像素：像素数据是若干段 LZFSE 压缩流，
    有的裸放（bvx2 开头），有的装在 KCBC 帧里（20 字节帧头）。"""
    channels = {b"BGRA": 4, b"RGBA": 4, b"ARGB": 4, b"ABGR": 4}.get(fmt)
    if channels is None or lzfse is None:
        return None
    expected = width * height * channels
    start = len(block)
    for magic in (b"bvx2", b"KCBC"):
        found = block.find(magic, 40)
        if 0 <= found < start:
            start = found
    if start >= len(block):
        return None
    pixels = bytearray()
    pos = start
    while len(pixels) < expected:
        magic = block[pos:pos + 4]
        if magic == b"KCBC":
            _rows, length = struct.unpack_from("<II", block, pos + 12)
            if pos + 20 + length > len(block):
                break
            pixels += lzfse.decompress(block[pos + 20: pos + 20 + length])
            pos += 20 + length
        elif magic == b"bvx2":
            pixels += lzfse.decompress(block[pos:])
            nxt = block.find(b"KCBC", pos)
            if nxt < 0:
                break
            pos = nxt
        else:
            break
    return bytes(pixels) if len(pixels) == expected else None


def _pixels_to_png(width, height, pixels, fmt):
    """把原始像素按格式摆正通道顺序，包成标准 PNG。"""
    rgba = bytearray(len(pixels))
    if fmt == b"BGRA":
        rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = \
            pixels[2::4], pixels[1::4], pixels[0::4], pixels[3::4]
    elif fmt == b"ARGB":
        rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = \
            pixels[1::4], pixels[2::4], pixels[3::4], pixels[0::4]
    elif fmt == b"ABGR":
        rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = \
            pixels[3::4], pixels[2::4], pixels[1::4], pixels[0::4]
    else:  # RGBA
        rgba[:] = pixels
    stride = width * 4
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += rgba[y * stride:(y + 1) * stride]
    def chunk(ctype, payload):
        c = struct.pack(">I", len(payload)) + ctype + payload
        return c + struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))


def car_icon(zf, app_dir):
    """备用路径：包里没有散装图标 PNG 时，去 Assets.car 里找。
    只看正方形图像块，名字带 icon 的优先，其次比像素大小，
    最大的一张通常就是 1024 的商店图标。没 lzfse 库时直接放弃。"""
    if lzfse is None:
        return None
    entry = app_dir + "Assets.car"
    if entry not in zf.entries:
        return None
    try:
        car = zf.read(entry)
        best = None
        for name, w, h, fmt, offset, length in _car_renditions(car):
            if not w or w != h:
                continue
            block = car[offset:offset + length]
            if b"bvx2" not in block and b"KCBC" not in block:
                continue                    # 没像素数据的占位块
            rank = ("icon" in name.lower(), w * h, length)
            if best is None or rank > best[0]:
                best = (rank, block, w, h, fmt)
        if best is None:
            return None
        _, block, w, h, fmt = best
        pixels = _car_pixels(block, w, h, fmt)
        if pixels is None:
            return None
        return _pixels_to_png(w, h, pixels, fmt)
    except Exception:
        return None


def find_app_plist(zf):
    for name in zf.entries:
        parts = name.split("/")
        if (len(parts) == 3 and parts[0] == "Payload"
                and parts[1].endswith(".app") and parts[2] == "Info.plist"):
            return name
    return None


def score_candidate(cand, plist, locked_bundle, want_version):
    """打分挑正主：包名与锁定的一致 > 包内版本对得上标签 > unsigned
    > 体积大；装机专用包名扣分。"""
    s = 0
    bundle = plist.get("CFBundleIdentifier", "")
    if locked_bundle and bundle == locked_bundle:
        s += 1000
    pver = plist.get("CFBundleShortVersionString", "")
    if pver and pver == want_version:
        s += 300
    name = cand["name"].lower()
    if "unsigned" in name:
        s += 100
    for bad in ("sidestore", "trollstore", "altstore", "esign", "scarlet"):
        if bad in name:
            s -= 200
    # 同版多包时优先作者推荐的普通版 standard，组件版 widgets 扣分
    if "standard" in name:
        s += 150
    if "widgets" in name:
        s -= 150
    s += min(cand["size"] // (1024 * 1024), 50)
    return s


def pick_icon(zf, app_dir, plist):
    """按 Info.plist 登记的图标名找图标，多档尺寸挑最大的一档。"""
    names = []
    icons = plist.get("CFBundleIcons") or {}
    primary = icons.get("CFBundlePrimaryIcon") or {}
    names += primary.get("CFBundleIconFiles") or []
    if plist.get("CFBundleIconFile"):
        names.append(plist["CFBundleIconFile"])
    candidates = []
    for entry in zf.entries:
        if not entry.startswith(app_dir) or not entry.lower().endswith(".png"):
            continue
        base = entry.rsplit("/", 1)[1]
        if any(base.startswith(n) for n in names) or base.startswith("AppIcon"):
            candidates.append(entry)
    if not candidates:
        return None
    best = max(candidates, key=lambda e: zf.entries[e][1])
    return zf.read(best)


def extract_app(cache_path):
    data = json.loads(cache_path.read_text(encoding="utf-8"))
    repo = data["repo"]
    latest = data["versions"][0]
    locked = data.get("bundle_id")
    icon_path = ICONS_DIR / f"{locked}.png" if locked else None

    # 最新版没变且图标还在就跳过
    if (data.get("extract") or {}).get("tag") == latest["tag"] \
            and latest["version"][:1].isdigit() \
            and "widgets" not in latest.get("download_url", "") \
            and icon_path and icon_path.exists():
        return f"– {repo}：最新版没变，跳过"

    scored = []
    for cand in latest["candidates"]:
        try:
            zf = RemoteZip(cand["url"])
            plist_name = find_app_plist(zf)
            if not plist_name:
                continue
            plist = plistlib.loads(zf.read(plist_name))
        except Exception:
            continue            # 单个候选读坏不连累整个应用
        score = score_candidate(cand, plist, locked, latest["version"])
        scored.append((score, cand, zf, plist, plist_name))
    if not scored:
        return f"✗ {repo}：候选 IPA 里都读不到 Info.plist"
    scored.sort(key=lambda x: x[0], reverse=True)
    _, cand, zf, plist, plist_name = scored[0]

    bundle = plist.get("CFBundleIdentifier", "")
    if not bundle:
        return f"✗ {repo}：挑中的 IPA 没有包名"
    app_dir = plist_name.rsplit("/", 1)[0] + "/"

    icon_path = ICONS_DIR / f"{bundle}.png"
    icon_note = "已有"
    if not icon_path.exists():
        icon_data = pick_icon(zf, app_dir, plist)
        if icon_data:
            ICONS_DIR.mkdir(exist_ok=True)
            icon_path.write_bytes(cgbi_to_png(icon_data))
            icon_note = "新抽"
        else:
            car_data = car_icon(zf, app_dir)     # 散装没有，去 Assets.car 找
            if car_data:
                ICONS_DIR.mkdir(exist_ok=True)
                icon_path.write_bytes(car_data)
                icon_note = "新抽（Assets.car）"
            else:
                icon_note = "包里没找到"

    latest["download_url"] = cand["url"]
    latest["size"] = cand["size"]
    # 标签不是数字版本号（如 nightly）时，用包里的真实版本号显示
    if not latest["version"][:1].isdigit():
        pver = plist.get("CFBundleShortVersionString", "")
        if pver:
            latest["version"] = pver
    data["bundle_id"] = bundle
    data["name"] = (plist.get("CFBundleDisplayName")
                    or plist.get("CFBundleName") or repo.split("/")[1])
    data["min_ios"] = plist.get("MinimumOSVersion", "")
    data["icon_file"] = icon_path.name if icon_path.exists() else ""
    data["extract"] = {"tag": latest["tag"], "asset": cand["name"]}
    cache_path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    multi = f"，从 {len(scored)} 个 IPA 里挑的" if len(scored) > 1 else ""
    return (f"✓ {repo}：{data['name']}（{bundle}）{multi}，图标{icon_note}")


def main():
    want = sys.argv[1:]
    files = sorted(CACHE_DIR.glob("*.json"))
    done = 0
    for f in files:
        repo = json.loads(f.read_text(encoding="utf-8"))["repo"]
        if want and repo not in want:
            continue
        done += 1
        try:
            print(extract_app(f))
        except Exception as e:
            print(f"✗ {repo}：{e}")
    if not done:
        print("没有可处理的缓存，先跑第 1 步 fetch.py。")


if __name__ == "__main__":
    main()
