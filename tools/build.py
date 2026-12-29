#!/usr/bin/env python3
# 第 3 步：组装。不联网，把缓存拼成 apps.json。
# 源信息全来自 sources.toml（精修段也在这步盖顶）；
# 下载地址在这步套 gh-proxy 加速，成品写到项目根目录 apps.json。
# 防空/防缩水：成品应用数比旧文件少就拒绝覆盖（--force 强行写）。
# 用法：python3 tools/build.py [--force]

import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
ACCEL_PREFIX = "https://gh-proxy.com/"


def accel(url):
    if url.startswith(ACCEL_PREFIX):
        return url
    return ACCEL_PREFIX + url


def load_toml(path):
    return tomllib.loads(path.read_text(encoding="utf-8"))


def build_app(repo, cache, cfg, overrides):
    """拼一个应用条目；没有包名（没跑 extract）返回 None。"""
    if not cache.get("bundle_id"):
        return None
    ov = overrides.get(repo, {})

    versions = []
    for v in cache["versions"]:
        # 版本号只留数字部分，老缓存里的英文后缀也在这清掉
        m = re.match(r"\d+(?:\.\d+)*", v["version"])
        versions.append({
            "version": m.group(0) if m else v["version"],
            "date": v["date"],
            "size": v["size"],
            "downloadURL": accel(v["download_url"]),
            "localizedDescription": v["notes"],
        })
    if cache.get("min_ios") and versions:
        versions[0]["minOSVersion"] = cache["min_ios"]

    latest = versions[0]
    app = {
        "name": cache["name"],
        "bundleIdentifier": cache["bundle_id"],
        "developerName": repo.split("/")[0],
        "category": ov.get("category") or cfg.get("category", ""),
        "subtitle": ov.get("subtitle") or cache.get("subtitle", ""),
        "localizedDescription": ov.get("description") or cache.get("description", ""),
        # 最新版镜像到顶层，兼容不读 versions 列表的老客户端
        "version": latest["version"],
        "versionDate": latest["date"],
        "versionDescription": latest["localizedDescription"],
        "downloadURL": latest["downloadURL"],
        "size": latest["size"],
        "versions": versions,
    }
    if cache.get("min_ios"):
        app["minOSVersion"] = cache["min_ios"]
    # 图标文件确实在 icons/ 里才写地址，免得拼出打不开的链接
    if cache.get("icon_file") and \
            (ROOT / "icons" / cache["icon_file"]).exists():
        app["iconURL"] = cfg["icon_base_url"] + cache["icon_file"]
    return app


def main():
    force = "--force" in sys.argv
    cfg_all = load_toml(ROOT / "sources.toml")
    src = cfg_all["source"]
    overrides = cfg_all.get("app", {})

    source = {
        "name": src["name"],
        "identifier": src["identifier"],
        "subtitle": src.get("subtitle", ""),
        "description": src.get("description", ""),
        "iconURL": src["icon_url"],
        "website": src["website"],
        "tintColor": src["tint_color"],
        "message": src["message"].strip(),
    }

    apps, skipped = [], []
    for repo in cfg_all.get("apps", []):
        cache_file = CACHE_DIR / (repo.replace("/", "--") + ".json")
        if not cache_file.exists():
            skipped.append(f"{repo}（没缓存，先跑 fetch）")
            continue
        cache = json.loads(cache_file.read_text(encoding="utf-8"))
        app = build_app(repo, cache, cfg_all, overrides)
        if app is None:
            skipped.append(f"{repo}（没包名，先跑 extract）")
            continue
        apps.append(app)
    # 按最新版日期从新到旧排，客户端照文件顺序显示，
    # 这样「最近更新」里就是新版在前
    apps.sort(key=lambda a: a["versions"][0]["date"], reverse=True)
    for name in skipped:
        print(f"– 跳过 {name}")

    out_path = ROOT / "apps.json"

    if not apps:
        print("✗ 一个应用都没拼出来，拒绝写文件，旧 apps.json 不动。")
        sys.exit(1)
    if out_path.exists() and not force:
        old_count = len(json.loads(
            out_path.read_text(encoding="utf-8")).get("apps", []))
        if len(apps) < old_count:
            print(f"✗ 新成品 {len(apps)} 个应用，比旧文件 {old_count} 个还少，"
                  f"拒绝覆盖。确认没问题就加 --force 强行写。")
            sys.exit(1)

    doc = {**source, "apps": apps}
    tmp = out_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    tmp.replace(out_path)
    print(f"✓ 已生成 {out_path.name}：{len(apps)} 个应用，"
          f"每个最多 {cfg_all.get('keep_versions', 3)} 个版本。")


if __name__ == "__main__":
    main()
