#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把日报 Markdown 转成移动端「逐条卡片」详情页。

每条资讯 = 一张卡片，整张卡片就是一个 <a>，点击直接跳原文。
由 push.py 在推送前调用，产物提交到仓库后经 GitHub Pages 发布。

用法：python detail.py report/report_2026-12-02.md
"""
import html
import json
import os
import re
import sys

TPL = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{day} 出口要闻日报</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box;-webkit-tap-highlight-color:transparent}}
body{{background:#f2f4f9;color:#1c2434;font-family:-apple-system,"PingFang SC","Noto Sans CJK SC",sans-serif;
  font-size:16px;line-height:1.6;padding-bottom:40px}}
.hero{{background:linear-gradient(135deg,#12296b 0%,#1f47a8 55%,#2a5fd0 100%);
  color:#fff;padding:26px 20px 22px;position:relative;overflow:hidden}}
.hero:after{{content:"";position:absolute;right:-40px;top:-40px;width:160px;height:160px;
  border:26px solid rgba(255,255,255,.07);border-radius:50%}}
.pill{{display:inline-block;font-size:12px;letter-spacing:.14em;padding:4px 12px;
  border:1px solid rgba(255,255,255,.45);border-radius:999px;margin-bottom:12px;opacity:.9}}
.hero h1{{font-size:23px;line-height:1.35;font-weight:800;letter-spacing:.5px}}
.hero h1 em{{font-style:normal;color:#ffd451}}
.meta{{margin-top:10px;font-size:12.5px;opacity:.78;line-height:1.7}}
.kpi{{display:flex;gap:8px;padding:0 16px;margin-top:-14px;position:relative;z-index:2}}
.kpi div{{flex:1;background:#fff;border-radius:12px;padding:12px 6px;text-align:center;
  box-shadow:0 3px 14px rgba(18,41,107,.09)}}
.kpi b{{display:block;font-size:22px;color:#1f47a8;line-height:1.2}}
.kpi span{{font-size:11.5px;color:#7b869c}}
section{{padding:0 16px;margin-top:24px}}
h2{{font-size:15px;font-weight:700;color:#12296b;padding-left:11px;position:relative;
  margin-bottom:12px;letter-spacing:.3px}}
h2:before{{content:"";position:absolute;left:0;top:2px;bottom:2px;width:4px;
  border-radius:2px;background:#1f47a8}}
.card{{display:block;background:#fff;border-radius:14px;padding:14px 40px 14px 16px;
  margin-bottom:10px;text-decoration:none;color:inherit;position:relative;
  box-shadow:0 2px 10px rgba(18,41,107,.06);transition:transform .12s}}
.card:active{{transform:scale(.985);background:#f7f9ff}}
.card .tag{{display:inline-block;font-size:11px;color:#5a7396;background:#eef2f8;
  padding:1px 7px;border-radius:5px;margin-left:6px;vertical-align:2px}}
.card .t{{font-size:15.5px;font-weight:600;line-height:1.5;color:#16233c}}
.card .b{{font-size:13.5px;color:#4a5b78;line-height:1.62;margin-top:8px;
  background:#f5f8fd;border-radius:8px;padding:8px 10px}}
.card .b i{{font-style:normal;color:#1f47a8;font-weight:600}}
.card .d{{font-size:12px;color:#93a0b5;margin-top:7px}}
.card:after{{content:"›";position:absolute;right:16px;top:50%;transform:translateY(-50%);
  font-size:24px;color:#c3cddd;font-weight:300}}
.card.no-link:after{{content:none}}
.foot{{padding:26px 20px 10px;font-size:11.5px;color:#93a0b5;line-height:1.8;text-align:center}}
.foot b{{color:#5a7396;font-weight:600}}
</style></head><body>
<div class="hero">
  <div class="pill">出口要闻 · 每日速览</div>
  <h1>出口<em>政策与管制</em><br>今日要点全解</h1>
  <div class="meta">覆盖海关总署 · 商务部 · 出口管制信息网<br>更新至 {day_cn}</div>
</div>
{kpi}
{sections}
<div class="foot">数据来源：<b>海关总署</b>、<b>商务部</b>、<b>中国出口管制信息网</b><br>
自动抓取生成，仅供内部参考，具体适用以官方原文为准。</div>
</body></html>"""


def parse(md):
    secs, cur, item = [], None, None
    for line in md.split("\n"):
        s = line.strip()
        if s.startswith("## "):
            cur = {"title": s[3:].strip(), "items": []}
            secs.append(cur)
            item = None
            continue
        if cur is None:
            continue
        if s.startswith("**") and "**" in s[2:]:
            title = s.split("**")[1].strip()
            tag = re.search(r"`(.+?)`", s)
            item = {"title": title, "tag": tag.group(1) if tag else "",
                    "date": "", "url": "", "brief": ""}
            cur["items"].append(item)
            continue
        if item is None:
            continue
        m = re.search(r"要点[：:]*\**\s*(\S.{10,})", s)
        if m:
            item["brief"] = m.group(1).strip()
            continue
        m = re.search(r"(?:采集日期|发布日期)[：:]\**\s*(\d{4}-\d{2}-\d{2})", s)
        if m:
            item["date"] = m.group(1)
            continue
        m = re.search(r"原文[：:]\s*\[.*?\]\((.+?)\)", s)
        if m:
            item["url"] = m.group(1)
    return secs


def fill_urls(secs, md_path, day):
    """md 正文里没有原文链接时，从同日 digest_*.json / candidates_*.json / state.json
    补全。（长图卡片只写「点底部逐条详情」，链接不落在文字里）"""
    if not day:
        return 0
    d = os.path.abspath(os.path.dirname(md_path))
    roots = [d, os.path.dirname(d), os.path.dirname(os.path.abspath(__file__))]

    amap = {}

    def put(title, url):
        t = re.sub(r"\s+", "", title or "")
        u = (url or "").strip()
        if t and u and u.startswith("http"):
            amap.setdefault(t, u)

    for r in roots:
        p = os.path.join(r, f"digest_{day}.json")
        if os.path.exists(p):
            try:
                for s in json.load(open(p, encoding="utf-8")).get("sections", []):
                    for it in s.get("items", []):
                        put(it.get("title", ""), it.get("url", ""))
            except Exception:
                pass
        p = os.path.join(r, f"candidates_{day}.json")
        if os.path.exists(p):
            try:
                for it in json.load(open(p, encoding="utf-8")):
                    put(it.get("标题", ""), it.get("URL", ""))
            except Exception:
                pass
        p = os.path.join(r, "state.json")
        if os.path.exists(p):
            try:
                st = json.load(open(p, encoding="utf-8"))
                for k in ("customs", "mofcom", "exportcontrol"):
                    for u, v in st.get(k, {}).items():
                        put(v.get("标题", ""), u)
                for u, v in st.get("rulings", {}).items():
                    put(v.get("商品名称", ""), v.get("详情页URL", ""))
            except Exception:
                pass

    n = 0
    for s in secs:
        for it in s["items"]:
            if it["url"]:
                continue
            u = amap.get(re.sub(r"\s+", "", it["title"]), "")
            if u:
                it["url"] = u
                n += 1
    return n


def build(md_path, out_path=None):
    md = open(md_path, encoding="utf-8").read()
    # 兼容旧格式：把裸露的 <a href> 统一成 Markdown 链接
    md = re.sub(r'<a\s+[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                r'[\2](\1)', md, flags=re.S | re.I)
    day = (re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(md_path)) or [None, ""])[1]
    if not day:
        m = re.search(r"(\d{4}-\d{2}-\d{2})", md)
        day = m.group(1) if m else ""
    secs = parse(md)
    filled = fill_urls(secs, md_path, day)

    secs = [s for s in secs if s["items"]]
    total = sum(len(s["items"]) for s in secs)
    linked = sum(1 for s in secs for it in s["items"] if it["url"])
    kpis = "".join(
        f'<div><b>{len(s["items"])}</b><span>{html.escape(s["title"].split("、")[-1].split("（")[0])}</span></div>'
        for s in secs[:3])

    blocks = []
    for s in secs:
        head = s["title"]
        cards = []
        for it in s["items"]:
            has_link = bool(it["url"])
            url = html.escape(it["url"]) if has_link else ""
            tag = (f'<span class="tag">{html.escape(it["tag"])}</span>'
                   if it["tag"] else "")
            brief = (f'<div class="b"><i>要点</i> {html.escape(it["brief"])}</div>'
                     if it.get("brief") else "")
            date = (f'<div class="d">{html.escape(it["date"])}</div>'
                    if it["date"] else "")
            inner = f'<div class="t">{html.escape(it["title"])}{tag}</div>{brief}{date}'
            if has_link:
                cards.append(f'<a class="card" href="{url}" target="_blank" '
                             f'rel="noopener">{inner}</a>')
            else:
                cards.append(f'<div class="card no-link">{inner}</div>')
        blocks.append(f'<section><h2>{html.escape(head)}</h2>{"".join(cards)}</section>')

    day_cn = f"{int(day[5:7])}月{int(day[8:10])}日" if day else ""
    page = TPL.format(day=day, day_cn=day_cn, kpi=f'<div class="kpi">{kpis}</div>' if kpis else "",
                      sections="".join(blocks))
    out_path = out_path or os.path.join(
        os.path.dirname(md_path), f"detail_{day}.html")
    open(out_path, "w", encoding="utf-8").write(page)
    msg = f"详情页: {out_path}（{total} 条卡片，{linked} 条可跳原文"
    if filled:
        msg += f"，其中 {filled} 条由 JSON 补链接"
    if total > linked:
        msg += f"，{total - linked} 条无原文链接"
    print(msg + "）")
    return out_path


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
