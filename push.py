#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把出口要闻长图推送到微信（GitHub Actions 版）：
  serverchan  Server酱（推荐：免费5条/天、微信内接收）
  pushplus    PushPlus
  wecom       企业微信群机器人

图床：sm.ms（主） -> catbox.moe（备），匿名上传，无需配置。
配置（环境变量或项目目录 .webhook）：
    SERVERCHAN_KEY=SCTxxxx
    PUSHPLUS_TOKEN=xxxx
    WECOM_WEBHOOK=https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxx
    KB_URL=https://...   # 可选
"""
import argparse
import base64
import hashlib
import json
import os
import re
import time
import urllib.parse
from datetime import date

import requests
from PIL import Image

# 图片直链代理：微信内置浏览器访问 jsDelivr / raw.githubusercontent 常超时，
# 用国内可用的 GitHub 加速前缀包一层。
IMG_PROXY = os.environ.get("IMG_PROXY", "https://ghfast.top").rstrip("/")

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(BASE, ".webhook")


def report_url_for(image):
    """逐条详情页：GitHub Pages 上的 detail_日期.html（移动端卡片列表，整卡可点跳原文）"""
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not repo:
        return ""
    owner, name = repo.split("/", 1)
    m = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(image))
    day = m.group(1) if m else str(date.today())
    # 带版本参数，避免微信/Pages CDN 缓存到当天早些时候的旧页面
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "report", f"detail_{day}.html")
    ver = int(os.path.getmtime(p)) if os.path.exists(p) else int(time.time())
    return (f"https://{owner.lower()}.github.io/{name}/"
            f"report/detail_{day}.html?v={ver}")


def md_brief(text, per_section=3, max_chars=1200):
    """把全文 Markdown 压成精简要点：每节只留前 N 条「标题 + 原文链接」。
    Server酱 的换行规则是「两个回车才算换行」，所以块与块之间用 \\n\\n 分隔。"""
    blocks, count, active = [], 0, False
    for line in text.split("\n"):
        s = line.strip()
        if s.startswith("## "):
            blocks.append(f"**{s[3:].strip()}**")
            count, active = 0, False
            continue
        if s.startswith("**") and "**" in s[2:]:
            if count < per_section:
                blocks.append("- " + s.split("**")[1].strip())
                count, active = count + 1, True
            else:
                active = False
            continue
        if s.startswith("- 原文：") and active and blocks:
            m = re.search(r"\[(.+?)\]\((.+?)\)", s)
            if m:
                blocks[-1] += f" [原文]({m.group(2)})"
    return "\n\n".join(blocks).strip()[:max_chars]


def md_sanitize(text):
    """推送前兜底：Server酱/企微的 Markdown 渲染器不认 HTML 标签，
    把残留的 <a href> 转成 [文字](URL)，并清掉常见行内标签。"""
    text = re.sub(r'<a\s+[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                  r'[\2](\1)', text, flags=re.S | re.I)
    text = re.sub(r'<a\s+[^>]*>(.*?)</a>', r'\1', text, flags=re.S | re.I)
    text = re.sub(r'<br\s*/?>', '\n', text, flags=re.I)
    for t in ("b", "strong", "em", "i", "u", "span", "font", "small", "sub", "sup"):
        text = re.sub(rf'</?{t}\s*/?>', '', text, flags=re.I)
    text = re.sub(r'<(?!/?(?:a)\b)[a-zA-Z/][^>]{0,80}>', '', text)
    return text.replace("&nbsp;", " ").replace("&amp;", "&")


def conf(key, default=""):
    v = os.environ.get(key, "").strip()
    if v:
        return v
    if os.path.exists(CFG):
        for line in open(CFG, encoding="utf-8"):
            line = line.strip()
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    return default


def _quiet_ssl():
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def shrink(path, limit_mb=4.5):
    if os.path.getsize(path) <= limit_mb * 1024 * 1024:
        return path
    im = Image.open(path).convert("RGB")
    out = path.rsplit(".", 1)[0] + "_s.jpg"
    im.save(out, "JPEG", quality=86, optimize=True)
    print(f"图片过大，已压缩: {os.path.getsize(out) / 1048576:.1f}MB")
    return out


def host_image(path, dest_name=None):
    """长图公网直链（微信内置浏览器可加载）：
    GitHub Actions 内：仓库 images/ + 国内 GitHub 加速代理（raw 直连在微信里会超时）
    本地运行：sm.ms -> catbox.moe 兜底
    """
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    branch = os.environ.get("JSDELIVR_BRANCH", "main")
    name = dest_name or os.path.basename(path)
    if repo:
        raw = (f"https://raw.githubusercontent.com/{repo}/{branch}/images/"
               + urllib.parse.quote(name))
        url = f"{IMG_PROXY}/{raw}"
        print("图床: ghfast 加速代理 ->", url[:90] + "...")
        return url
    img = shrink(path)
    try:
        r = requests.post("https://sm.ms/api/v2/upload",
                          files={"smfile": (name, open(img, "rb").read())},
                          headers={"User-Agent": "export-daily/1.0"},
                          timeout=90, verify=False)
        d = r.json()
        if d.get("success"):
            print("图床: sm.ms")
            return d["data"]["url"]
        if d.get("code") == "image_repeated" and d.get("images"):
            return d["images"]
        print("sm.ms 失败:", str(d)[:120])
    except Exception as e:
        print("sm.ms 异常:", str(e)[:100])
    r = requests.post("https://catbox.moe/user/api.php",
                      data={"reqtype": "fileupload"},
                      files={"fileToUpload": (name, open(img, "rb").read())},
                      headers={"User-Agent": "export-daily/1.0"},
                      timeout=120, verify=False)
    url = r.text.strip()
    if url.startswith("http"):
        print("图床: catbox.moe")
        return url
    raise SystemExit(f"图床上传失败，最后响应: {r.text[:120]}")


def push_serverchan(title, summary, img_url, kb_url, report_url="", full_text=""):
    key = conf("SERVERCHAN_KEY")
    if not key:
        raise SystemExit("未配置 SERVERCHAN_KEY")
    _quiet_ssl()
    # 版面顺序：长图置顶（第一屏就是报纸版式）-> 精简要点 -> 文字版链接
    parts = []
    if img_url:
        parts.append(f"![出口要闻日报]({img_url})")
    tail = []
    if report_url:
        tail.append(f"[📖 逐条详情 · 点开可跳原文]({report_url})")
    if kb_url:
        tail.append(f"[📚 完整知识库]({kb_url})")
    if tail:
        parts.append(" · ".join(tail))
    desp = "\n\n".join(parts)
    r = requests.post(f"https://sctapi.ftqq.com/{key}.send",
                      data={"title": title[:32], "desp": desp},
                      timeout=30, verify=False)
    print("serverchan:", r.status_code, r.text[:200])
    d = r.json()
    if d.get("code") == 40001:
        raise SystemExit("Server酱 免费版当日 5 条配额已用尽（次日 0 点重置）")
    if d.get("code") != 0:
        raise SystemExit(f"Server酱推送失败: {r.text[:200]}")
    print("desp 预览:\n" + desp[:600])


def push_pushplus(title, summary, img_url, kb_url, report_url=""):
    token = conf("PUSHPLUS_TOKEN")
    if not token:
        raise SystemExit("未配置 PUSHPLUS_TOKEN")
    _quiet_ssl()
    html = (f'<p style="font-size:15px;line-height:1.7;">{summary}</p>'
            + (f'<p><a href="{report_url}" style="font-size:16px;">📄 点击查看全文</a></p>'
               if report_url else "")
            + (f'<p><img src="{img_url}" style="width:100%;border-radius:8px;"/></p>'
               if img_url else "")
            + (f'<p><a href="{kb_url}">查看完整知识库</a></p>' if kb_url else ""))
    r = requests.post("https://www.pushplus.plus/send", json={
        "token": token, "title": title, "content": html, "template": "html"},
        timeout=30, verify=False)
    print("pushplus:", r.status_code, r.text[:300])


def push_wecom(image, title, summary, kb_url, report_url=""):
    hook = conf("WECOM_WEBHOOK")
    if not hook:
        raise SystemExit("未配置 WECOM_WEBHOOK")
    _quiet_ssl()
    # 企微 image 消息：base64 后须 <2MB，故原图压到 1.4MB 以内
    img = shrink(image, 1.4)
    raw = open(img, "rb").read()
    r = requests.post(hook, json={"msgtype": "image", "image": {
        "base64": base64.b64encode(raw).decode(),
        "md5": hashlib.md5(raw).hexdigest()}}, timeout=60, verify=False)
    print("wecom image:", r.text[:150])
    md = (f"## {title}\n{summary}"
          + (f"\n[📄 点此查看全文]({report_url})" if report_url else "")
          + (f"\n[查看完整知识库]({kb_url})" if kb_url else ""))
    r2 = requests.post(hook, json={"msgtype": "markdown",
                                   "markdown": {"content": md[:4000]}},
                       timeout=30, verify=False)
    print("wecom markdown:", r2.text[:150])
    if r2.json().get("errcode") not in (0, None):
        raise SystemExit(f"企业微信推送失败: {r2.text[:150]}")


CHANNELS = {"serverchan": push_serverchan, "pushplus": push_pushplus,
            "wecom": push_wecom}

ENV_OF = {"serverchan": "SERVERCHAN_KEY", "pushplus": "PUSHPLUS_TOKEN",
          "wecom": "WECOM_WEBHOOK"}


def detect_channels():
    """返回所有已配置的通道：多通道并行，互为兜底。"""
    return [ch for ch, env in ENV_OF.items() if conf(env)]


def detect_channel():
    chs = detect_channels()
    return chs[0] if chs else None


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--title", default="出口要闻日报")
    ap.add_argument("--summary", default="")
    ap.add_argument("--kb-url", default="")
    ap.add_argument("--channel", default="",
                    help="指定通道，逗号分隔；留空=所有已配置通道并行")
    ap.add_argument("--no-host", action="store_true", help="跳过图床上传")
    ap.add_argument("--img-url", default="")
    ap.add_argument("--text-file", default="",
                    help="全文 Markdown 文件，嵌入推送消息（点开即读全文）")
    a = ap.parse_args()

    if a.channel.strip():
        chs = [c.strip() for c in a.channel.split(",") if c.strip() in CHANNELS]
    else:
        chs = detect_channels()
    if not chs:
        raise SystemExit("未配置任何推送通道（SERVERCHAN_KEY / PUSHPLUS_TOKEN / "
                         "WECOM_WEBHOOK）")

    full_text = ""
    if a.text_file and os.path.exists(a.text_file):
        full_text = md_sanitize(open(a.text_file, encoding="utf-8").read())
    a.summary = md_sanitize(a.summary or "")
    report_url = report_url_for(a.image)
    kb = a.kb_url or conf("KB_URL")

    # 每个通道独立执行：任一失败不影响其他通道送达
    img_url, ok, fail = "", [], []
    for ch in chs:
        try:
            if ch == "wecom":
                push_wecom(a.image, a.title, a.summary, kb, report_url)
            else:
                if not img_url:
                    img_url = a.img_url or ("" if a.no_host else host_image(a.image))
                CHANNELS[ch](a.title, a.summary, img_url, kb, report_url, full_text)
            ok.append(ch)
        except SystemExit as e:
            fail.append(f"{ch}: {e}")
            print(f"[{ch}] 失败: {e}")
        except Exception as e:
            fail.append(f"{ch}: {e}")
            print(f"[{ch}] 异常: {e}")

    print(f"\n推送完成 → 成功: {ok or '无'} | 失败: {fail or '无'}")
    if not ok:
        raise SystemExit("所有通道均失败: " + "; ".join(fail))
