#!/usr/bin/env python3
"""Deal-Spotting Radar 数据抓取器
抓公开免费源 -> 合并人工条目 -> deals.json（同格式）
源：Epic免费游戏API、GitHub公开Release、公开RSS（配置在feeds.json，可增删）
纪律：违法/积分攒流量/绑卡付费冒充免费 一律过滤；人工条目优先，自动条目只补新。
用法：python3 fetch.py [--dry-run]
"""
import json, os, re, sys, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from pathlib import Path

BASE = Path(__file__).parent
TZ = timezone(timedelta(hours=8))
NOW = datetime.now(TZ)
UA = {"User-Agent": "DealSpottingRadar/0.4 (+https://github.com/chiypa/deal-spotting-radar)"}
BLOCK = ["积分", "签到攒", "破解", "盗版", "刷量", "接码平台", "黑卡", "cc号"]

def get(url, timeout=25):
    headers = dict(UA)
    token = os.environ.get("GITHUB_TOKEN")
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def clean(s): return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()

def blocked(text): return any(b in text for b in BLOCK)

def fetch_epic():
    out = []
    try:
        data = json.loads(get("https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions?locale=zh-CN&country=CN&allowCountries=CN"))
        for e in data["data"]["Catalog"]["searchStore"]["elements"]:
            promos = (e.get("promotions") or {}).get("promotionalOffers") or []
            upcoming = (e.get("promotions") or {}).get("upcomingPromotionalOffers") or []
            slug = e.get("productSlug") or (e.get("catalogNs", {}).get("mappings") or [{}])[0].get("pageSlug")
            if not slug: continue
            for group, cat, status in [(promos, "今日可领", "可领取"), (upcoming, "即将过期", "即将开始")]:
                for g in group:
                    for o in g.get("promotionalOffers", []):
                        if o.get("discountSetting", {}).get("discountPercentage") != 0: continue
                        end = o.get("endDate")
                        out.append({
                            "id": "epic-auto-" + slug, "name": f"Epic 免费《{e['title']}》",
                            "grade": "S", "cat": cat, "status": status,
                            "deadline": end.replace("Z", "+00:00") if end else None,
                            "card": False, "realname": False, "region": "国区可领",
                            "desc": clean(e.get("description"))[:120] or "Epic 商店限时免费，领取后永久入库。",
                            "url": f"https://store.epicgames.com/p/{slug}", "kind": "游戏",
                            "source": "Epic API", "fetched_at": NOW.isoformat()})
    except Exception as ex:
        print(f"[warn] Epic 抓取失败: {ex}", file=sys.stderr)
    return out

# 关注的公开仓库 Release（免费工具更新）
GH_REPOS = ["luobinger/PerkRadar"]
def fetch_github():
    out = []
    for repo in GH_REPOS:
        try:
            rels = json.loads(get(f"https://api.github.com/repos/{repo}/releases?per_page=1"))
            if not rels: continue
            r = rels[0]
            out.append({
                "id": "gh-" + repo.replace("/", "-").lower(), "name": f"{repo} {r['tag_name']} 发布",
                "grade": "C", "cat": "永久免费", "status": "自动抓取",
                "deadline": None, "card": False, "realname": False, "region": "全球",
                "desc": clean(r.get("name") or r.get("body"))[:120],
                "url": r["html_url"], "kind": "AI工具",
                "source": "GitHub Release", "fetched_at": NOW.isoformat()})
        except Exception as ex:
            print(f"[warn] GitHub {repo} 失败: {ex}", file=sys.stderr)
    return out

def fetch_rss():
    """feeds.json: [{"name":"源名","url":"https://.../feed","kind":"AI工具"}] 无文件则跳过"""
    out = []
    cfg = BASE / "feeds.json"
    if not cfg.exists(): return out
    for feed in json.loads(cfg.read_text(encoding="utf-8")):
        try:
            root = ET.fromstring(get(feed["url"]))
            for item in root.iter("item"):
                title = clean(item.findtext("title")); link = clean(item.findtext("link"))
                desc = clean(item.findtext("description"))[:120]
                if not title or blocked(title + desc): continue
                if not any(k in title + desc for k in ["免费", "free", "Free", "赠", "限免"]): continue
                out.append({
                    "id": "rss-" + re.sub(r"\W+", "-", link)[-40:], "name": title[:60],
                    "grade": "C", "cat": "今日可领", "status": "自动抓取，待核实",
                    "deadline": None, "card": False, "realname": False, "region": "见原文",
                    "desc": desc, "url": link, "kind": feed.get("kind", "AI工具"),
                    "source": feed["name"], "fetched_at": NOW.isoformat()})
        except Exception as ex:
            print(f"[warn] RSS {feed.get('name')} 失败: {ex}", file=sys.stderr)
    return out

def main():
    dry = "--dry-run" in sys.argv
    path = BASE / "deals.json"
    old = json.loads(path.read_text(encoding="utf-8"))
    manual = [d for d in old["deals"] if not d.get("source")]
    fetched = fetch_epic() + fetch_github() + fetch_rss()
    seen = {d["id"] for d in manual} | {d["url"] for d in manual}
    added = []
    for d in fetched:
        if d["id"] in seen or d["url"] in seen or blocked(d["name"] + d["desc"]): continue
        seen.add(d["id"]); added.append(d)
    # 某个源本次一条都没抓到（接口限流/宕机）时，保留它上次的条目，别把站抓空；
    # 已过期的旧自动条目不保留。源恢复后新条目会自然替换。
    live_sources = {d["source"] for d in fetched}
    kept = []
    for d in old["deals"]:
        if not d.get("source") or d["source"] in live_sources: continue
        if d["id"] in seen: continue
        dl = d.get("deadline")
        if dl:
            try:
                if datetime.fromisoformat(dl) < NOW: continue
            except ValueError:
                pass
        seen.add(d["id"]); kept.append(d)
        print(f"[keep] {d['source']} 本次无数据，保留旧条目 {d['name']}", file=sys.stderr)
    deals = manual + added + kept
    # 内容没变（忽略抓取时间戳）就不写文件，避免定时任务天天空提交
    def strip(ds): return [{k: v for k, v in d.items() if k != "fetched_at"} for d in ds]
    if strip(deals) == strip(old["deals"]):
        print(f"内容无变化（{len(deals)} 条），不写入")
        return
    result = {"updated_at": NOW.isoformat(), "note": old.get("note", ""), "deals": deals}
    print(f"人工 {len(manual)} + 自动新增 {len(added)} = {len(deals)} 条")
    for d in added: print(f"  + [{d['source']}] {d['name']} 截止 {d['deadline']}")
    if dry:
        print("(dry-run，未写入)"); return
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入 {path}")

if __name__ == "__main__":
    main()
