#!/usr/bin/env python3
# 第 1 步：拉取。只调 GitHub 接口，不下载 IPA。
# 每应用拉仓库简介、发布列表、版本说明，写成 cache/<作者>--<仓库>.json。
# 用法：python3 tools/fetch.py [作者/仓库 ...]（不带参数 = 清单全部）
# 有 GITHUB_TOKEN 环境变量就用（额度 5000 次/小时），没有是 60 次/小时。

import json
import os
import re
import sys
import time
import tomllib
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
NOTES_LIMIT = 500        # 版本说明字数上限
USER_AGENT = "IPAStore-fetch/1.0"


def gh_get(url):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
        **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}),
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def clean_notes(text):
    """把发布正文（Markdown）清理成纯文本：剥掉引用、表格、分隔线等
    标记，整行删掉构建号、IPA 文件名、SHA-256 这类元数据行，
    超长时在整行结尾处收住，不把一句话截一半。"""
    if not text:
        return ""
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*>\s?", "", text, flags=re.M)            # 引用块的 >
    text = re.sub(r"(\*\*|__|\*|_|`)", "", text)
    text = re.sub(r"^\s*[-*+]\s+", "· ", text, flags=re.M)
    text = re.sub(r"\\(?=[^\w]|$)", "", text, flags=re.M)       # 残留的转义反斜杠
    lines = []
    for line in text.splitlines():
        s = line.strip()
        if re.match(r"(构建号|IPA\s*文件|SHA-?256|SHA-?1|MD5|校验码|哈希)\s*[:：]", s, re.I):
            continue                                # 元数据行，整行不要
        if re.fullmatch(r"[0-9a-fA-F]{32,}", s):
            continue                                # 一整行都是哈希值
        if s.startswith("|"):
            continue                                # Markdown 表格行
        if re.fullmatch(r"[-*_]{3,}", s):
            continue                                # 分隔线 ---
        if re.fullmatch(r"\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]", s, re.I):
            continue                                # GitHub 提示块标记
        lines.append(line)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if len(text) > NOTES_LIMIT:
        cut = text[:NOTES_LIMIT]
        if "\n" in cut:
            cut = cut[:cut.rfind("\n")]             # 在整行结尾收住
        text = cut.strip()
    return text


def make_subtitle(description):
    """副标题原料：取仓库简介的第一小段。"""
    if not description:
        return ""
    seg = re.split(r"\s*[|｜—–~·•]\s*|\s+-\s+|。|，|,", description.strip())[0].strip()
    if len(seg) > 30:
        seg = seg[:30]
        if " " in seg[15:]:            # 英文别把单词截一半
            seg = seg[:seg.rfind(" ")].rstrip()
    return seg


def version_from_tag(tag):
    v = tag[1:] if tag[:1] in ("v", "V") else tag
    # 版本号只留数字部分：2.0.4-terminus、2.2.2-pre2 显示成 2.0.4、2.2.2
    m = re.match(r"\d+(?:\.\d+)*", v)
    return m.group(0) if m else v


def fetch_readme_intro(repo):
    """仓库没简介时，拿 README 第一段兜底当介绍。"""
    try:
        req = urllib.request.Request(
            f"https://raw.githubusercontent.com/{repo}/HEAD/README.md",
            headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as resp:
            md = resp.read().decode("utf-8", "ignore")
    except Exception:
        return ""
    for block in re.split(r"\n\s*\n", md):
        block = block.strip()
        if not block or block.startswith(("#", "!", "<", "[", "-", "*", "|", ">")):
            continue
        text = clean_notes(block).replace("\n", " ")
        if len(text) >= 10:
            return text[:200]
    return ""


def pick_by_name(candidates):
    """多个 IPA 先按文件名暂定一个（extract 会再读包核准）：
    unsigned 优先，装机专用包靠后，其余体积大的优先。"""
    def score(c):
        name = c["name"].lower()
        s = 0
        if "unsigned" in name:
            s += 100
        for bad in ("sidestore", "trollstore", "altstore", "esign", "scarlet"):
            if bad in name:
                s -= 50
        return (s, c["size"])
    return max(candidates, key=score)


def fetch_app(repo, cfg):
    """拉一个应用，返回缓存 dict；没有带 IPA 的版本时返回 None。"""
    info = gh_get(f"{API}/repos/{repo}")
    description = (info.get("description") or "").strip()

    releases = gh_get(f"{API}/repos/{repo}/releases?per_page=100")
    versions = []
    for rel in releases:
        if rel.get("draft"):
            continue
        if rel.get("prerelease") and not cfg["include_prerelease"]:
            continue
        ipas = [a for a in rel.get("assets", [])
                if a["name"].lower().endswith(".ipa")]
        if not ipas:
            continue
        candidates = [{
            "name": a["name"],
            "size": a["size"],
            "url": a["browser_download_url"],
        } for a in ipas]
        picked = pick_by_name(candidates)
        notes = clean_notes(rel.get("body") or "") \
            or clean_notes(rel.get("name") or "") \
            or "暂无更新说明"
        versions.append({
            "version": version_from_tag(rel["tag_name"]),
            "tag": rel["tag_name"],
            "date": rel.get("published_at") or rel.get("created_at") or "",
            "size": picked["size"],
            "download_url": picked["url"],
            "candidates": candidates,
            "notes": notes,
        })
        if len(versions) >= cfg["keep_versions"]:
            break

    if not versions:
        return None

    if not description:
        description = fetch_readme_intro(repo)
    return {
        "repo": repo,
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "repo_description": description,
        "subtitle": make_subtitle(description),
        "description": description,
        "versions": versions,
    }


def main():
    cfg_all = tomllib.loads((ROOT / "sources.toml").read_text(encoding="utf-8"))
    cfg = {
        "keep_versions": cfg_all.get("keep_versions", 3),
        "include_prerelease": cfg_all.get("include_prerelease", False),
    }
    repos = sys.argv[1:] or cfg_all.get("apps", [])
    CACHE_DIR.mkdir(exist_ok=True)

    ok, fail, no_ipa = [], [], []
    for repo in repos:
        # 单个应用可在 [app."owner/repo"] 里单独开预发布
        ov = cfg_all.get("app", {}).get(repo, {})
        app_cfg = dict(cfg)
        if "include_prerelease" in ov:
            app_cfg["include_prerelease"] = ov["include_prerelease"]
        try:
            data = fetch_app(repo, app_cfg)
        except urllib.error.HTTPError as e:
            fail.append(repo)
            hint = "（多半是接口额度用完，等一小时或配 GITHUB_TOKEN）" \
                if e.code in (403, 429) else ""
            print(f"✗ {repo}：接口出错 HTTP {e.code}{hint}，旧缓存保留不动")
            continue
        except Exception as e:
            fail.append(repo)
            print(f"✗ {repo}：{e}，旧缓存保留不动")
            continue
        if data is None:
            no_ipa.append(repo)
            print(f"– {repo}：没有带 IPA 的发布，跳过")
            continue
        out = CACHE_DIR / (repo.replace("/", "--") + ".json")
        # 最新版没变时，把 extract 已核准的字段（包名、真名、图标、
        # 最新版的下载地址）和原拉取时间从旧缓存带过来：省得第二步
        # 白跑，也避免每次运行都刷新时间戳、产生只有时间变化的提交
        if out.exists():
            try:
                old = json.loads(out.read_text(encoding="utf-8"))
            except Exception:
                old = {}
            # 标签相同但包大小/发布时间变了（如 nightly 换包），不带旧字段，
            # 让 extract 重新解包读真实版本号
            if old.get("versions") and \
                    old["versions"][0]["tag"] == data["versions"][0]["tag"] and \
                    old["versions"][0]["size"] == data["versions"][0]["size"] and \
                    old["versions"][0]["date"] == data["versions"][0]["date"]:
                for k in ("bundle_id", "name", "min_ios", "icon_file",
                          "extract", "fetched_at"):
                    if k in old:
                        data[k] = old[k]
                data["versions"][0]["download_url"] = \
                    old["versions"][0]["download_url"]
                data["versions"][0]["size"] = old["versions"][0]["size"]
                # extract 用包里真实版本号替换过标签版的，一并带过来
                if old["versions"][0]["version"] != \
                        data["versions"][0]["version"]:
                    data["versions"][0]["version"] = \
                        old["versions"][0]["version"]
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        vs = "、".join(v["version"] for v in data["versions"])
        ok.append(repo)
        print(f"✓ {repo}：{len(data['versions'])} 个版本（{vs}）")

    print(f"\n完成：成功 {len(ok)}，无 IPA {len(no_ipa)}，失败 {len(fail)}"
          f"（共 {len(repos)} 个）")
    if fail:
        print("失败的下次再跑会自动重试，它们的旧缓存没被动过。")


if __name__ == "__main__":
    main()
