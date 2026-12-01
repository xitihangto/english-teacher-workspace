#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公众号文章取图：一条命令把正文图片按文档顺序抓下来，并打印尺寸表。

用法:
    python3 wx_grab.py "<mp.weixin.qq.com 的文章 URL>" [输出目录]

为什么要有这个脚本
    公众号正文的图片地址在 data-src 上，用 `data-src="([^"]+)"` 这种宽正则去抓，
    会捞到页面 JS 里的模板碎片（`').concat(r,'`、`' + hit_biz_headimg + '`），
    多出几条假图片。这里只认 https://mmbiz.qpic.cn/ 开头的地址。

顺序为什么不会乱
    编号来自「文档里出现的先后」，在下载之前就定好；并发只负责下载，
    每个任务写自己那个编号的文件，与谁先下完无关。

跨平台
    只用 Python 3 标准库（urllib / concurrent.futures），macOS 与 Linux 都能跑，
    不需要无头浏览器，也不需要 Pillow。

不做的事
    不删任何文件。疑似广告图只是「标记 + 不推荐送识别」，文件照样留着，
    免得判据出错把真卷面丢掉。
"""
import concurrent.futures as cf
import pathlib
import re
import sys
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
IMG_HOST = "https://mmbiz.qpic.cn/"
WORKERS = 6


def fetch_html(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Referer": "https://mp.weixin.qq.com/",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="ignore")


def title_of(html):
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
    if not m:
        return "(未取到标题)"
    t = re.sub(r"<[^>]+>", "", m.group(1))
    return re.sub(r"\s+", " ", t).strip()


def image_urls(html):
    """只认 mmbiz.qpic.cn，按文档顺序去重。"""
    raw = re.findall(r'data-src="(' + re.escape(IMG_HOST) + r'[^"]+)"', html)
    seen, out = set(), []
    for u in raw:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def ext_of(url):
    return ".png" if "mmbiz_png" in url else ".jpg"


def download(url, dest):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Referer": "https://mp.weixin.qq.com/",
    })
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                dest.write_bytes(r.read())
            return True
        except Exception:
            if attempt == 2:
                return False
    return False


def img_size(path):
    """读图片头拿宽高，不依赖 Pillow。读不出就返回 (0, 0)，由调用方按“未知”处理。"""
    try:
        data = path.read_bytes()
    except Exception:
        return 0, 0
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:2] == b"\xff\xd8":
        i, n = 2, len(data)
        while i < n - 9:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            seg = int.from_bytes(data[i + 2:i + 4], "big")
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                          0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h = int.from_bytes(data[i + 5:i + 7], "big")
                w = int.from_bytes(data[i + 7:i + 9], "big")
                return w, h
            i += 2 + seg
    return 0, 0


def median(vals):
    vals = sorted(vals)
    if not vals:
        return 0
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) // 2


def main():
    if len(sys.argv) < 2:
        print('用法: python3 wx_grab.py "<mp.weixin.qq.com 的文章 URL>" [输出目录]')
        return 2
    url = sys.argv[1]
    outdir = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else "wx_imgs")
    outdir.mkdir(parents=True, exist_ok=True)

    print("抓取文章…")
    try:
        html = fetch_html(url)
    except Exception as e:
        print(f"抓取失败：{e}")
        print("→ 链接可能已失效、被限流，或需要关注才能看。把图片直接发给用户，别在请求上反复重试。")
        return 2
    print("标题:", title_of(html))

    urls = image_urls(html)
    if not urls:
        print("没有找到图片（正文可能是纯文字，或页面返回了「环境异常」）。")
        print("→ 把这一篇的图片直接发给用户，或按规范/04 §2.2 末尾的「抓不到图时」处理。")
        return 2
    print(f"图片 {len(urls)} 张（已按文档顺序编号）")

    tasks = []
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for i, u in enumerate(urls, 1):
            dest = outdir / f"{i:02d}{ext_of(u)}"
            tasks.append((i, dest, ex.submit(download, u, dest)))
        results = [(i, dest, fut.result()) for i, dest, fut in tasks]

    rows, heights = [], []
    for i, dest, ok in results:
        if not ok:
            rows.append((i, dest, 0, 0, 0, "下载失败"))
            continue
        w, h = img_size(dest)
        size = dest.stat().st_size
        rows.append((i, dest, w, h, size, ""))
        if h:
            heights.append(h)

    med_h = median(heights)
    print()
    print(f"{'序号':<4}{'尺寸':<13}{'大小':<9}判断")
    keep = []
    for i, dest, w, h, size, note in rows:
        if not note:
            if not h:
                note = "尺寸未知，保留"
            elif h < med_h * 0.5:
                note = "疑似广告（太扁）"
            elif w and w / h > 2.2:
                note = "疑似广告（过宽）"
            else:
                note = "卷面"
            if note == "卷面" or note.startswith("尺寸未知"):
                keep.append(i)
        dims = f"{w}x{h}" if h else "?"
        print(f"{i:<4}{dims:<13}{size/1024:6.0f}KB  {note}")

    print()
    if keep:
        print(f"建议送识别：第 {keep[0]}–{keep[-1]} 张里标「卷面」的 {len(keep)} 张"
              f"（疑似广告不要删，留着备查）")
    print(f"目录：{outdir.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
