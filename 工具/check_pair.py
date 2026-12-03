# -*- coding: utf-8 -*-
"""核对：每份批改稿里「二、学生作文」的原文，是否就是同名编号的转录文件。

为什么要有这一步：写批注时若凭印象复述原文，很容易把 A 篇的原文写到 B 篇的稿子里。
这类错误字数正常、版式正常、编号自洽，`check.py` 完全查不出来，只有把成品里的原文
和转录文件逐字比对才抓得住。

    ./工具/py 工具/check_pair.py                # 默认查 生成物/ 下所有成品
    ./工具/py 工具/check_pair.py 生成物/某目录    # 指定成品目录
    ./工具/py 工具/check_pair.py 成品目录 原料目录

退出码：全部对上为 0，有错位为 1。
"""
import difflib
import glob
import os
import re
import sys

from docx import Document

SRC = "原料"
OUT = "生成物"


def norm(s):
    return re.sub(r"\s+", " ", s.lower()).strip()


def essay_of(docx_path):
    """取「二、学生作文」到「三、修改意见」之间的正文。"""
    txt, on = [], False
    for p in Document(docx_path).paragraphs:
        t = p.text.strip()
        if t.startswith("二、学生作文"):
            on = True
            continue
        if t.startswith("三、修改意见"):
            break
        if on:
            txt.append(t)
    return norm(" ".join(txt))


def load_sources(src_root):
    """收录 原料/ 下所有 NN.md（不限层级，取文件名前两位作编号）。"""
    mds = {}
    for f in glob.glob(f"{src_root}/**/[0-9][0-9].md", recursive=True):
        body = open(f, encoding="utf-8").read()
        body = body.split("---", 1)[1] if "---" in body else body
        mds[os.path.basename(f)[:2]] = norm(body)
    return mds


def main():
    out_root = sys.argv[1] if len(sys.argv) > 1 else OUT
    src_root = sys.argv[2] if len(sys.argv) > 2 else SRC
    mds = load_sources(src_root)
    if not mds:
        print(f"没找到转录文件：{src_root}/**/NN.md")
        return 1

    files = [f for f in sorted(glob.glob(f"{out_root}/**/*.docx", recursive=True))
             if not os.path.basename(f).startswith("~$")]   # 跳过 Word 锁文件
    if not files:
        print(f"没找到成品：{out_root}/**/*.docx")
        return 1

    bad = []
    for d in files:
        no = os.path.basename(d)[:2]
        if no not in mds:
            continue
        got = essay_of(d)
        best = max(mds, key=lambda k: difflib.SequenceMatcher(None, got, mds[k]).ratio())
        if best != no:
            bad.append((os.path.basename(d), f"实际是 {best} 号"))
    if bad:
        print("编号与原文不符：")
        for name, why in bad:
            print(f"  {name} —— {why}")
        return 1
    print(f"全部对上（{len(files)} 份）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
