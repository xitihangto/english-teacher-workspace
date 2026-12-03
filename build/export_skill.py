#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""导出技能包：<用户文档目录>/技能包-<仓库名>-<YYYYMMDD>.zip。
【2026-12-03 停用】用户决定不再导出技能包，一切以仓库在线版为准。本脚本停止维护，仅留档备查。

    python3 build/export_skill.py v1.22            # 全量生成 + 打包
    python3 build/export_skill.py --zip-only v1.22 # 只重新打包（改过包里文件后用）
    ... --keep-dir                                  # 保留中间目录（排查时才用）

技能包是仓库的自述，不是教学产物，**不放 `生成物/`**（那是给 Word 成品的）。
包内每个文件都由仓库生成，不依赖上一版技能包做底稿。
"""
import os
import pathlib
import re
import shutil
import sys
import zipfile
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parent.parent


def documents_dir() -> pathlib.Path:
    """用户文档目录：macOS/Windows 是 ~/Documents，Linux 先看 XDG_DOCUMENTS_DIR。"""
    xdg = os.environ.get("XDG_DOCUMENTS_DIR")
    if xdg and pathlib.Path(xdg).is_dir():
        return pathlib.Path(xdg)
    return pathlib.Path.home() / "Documents"


OUT = documents_dir()

# 包名要能看出是哪个仓库：技能包-<仓库名>-<YYYYMMDD>
REPO_NAME = "english-teacher-workspace"


def check_deps_manifest():
    """导出前对一次账：预热脚本的依赖必须和 工具/py 的 DEPS、工具/要求.json 一致。

    这三处分开写是有意的（py 是 bash、warmup 是 python、清单给 agent 看），
    但分开写就会漂。宁可打包时报错，也不要装到别人机器上才发现少装一个。
    """
    import json
    py_sh = (ROOT / "工具/py").read_text(encoding="utf-8")
    warm = (ROOT / "工具/warmup.py").read_text(encoding="utf-8")
    man = json.loads((ROOT / "工具/要求.json").read_text(encoding="utf-8"))
    req = man["python"]["required"]

    m = re.search(r"^DEPS=\(([^)]*)\)", py_sh, re.M)
    if not m:
        sys.exit("工具/py 里找不到 DEPS=(...) 这一行，导出中止")
    py_deps = {x.strip().strip('"\'') for x in m.group(1).split() if x.strip()}

    m2 = re.search(r"^REQUIRED = \[(.*?)\]", warm, re.M | re.S)
    if not m2:
        sys.exit("工具/warmup.py 里找不到 REQUIRED = [...] 这一行，导出中止")
    warm_req = set(re.findall(r'"([^"]+)"', m2.group(1)))

    if warm_req != set(req) or py_deps != set(req):
        sys.exit(
            "依赖清单对不上，导出中止（三处必须一致）：\n"
            f"  工具/py DEPS         = {sorted(py_deps)}\n"
            f"  工具/warmup.py REQUIRED = {sorted(warm_req)}\n"
            f"  工具/要求.json required = {sorted(req)}"
        )


def pkg_name(day: str) -> str:
    return f"技能包-{REPO_NAME}-{day.replace('-', '')}"

# 源文件 → 包内路径
OVERLAY = {
    "工具/py": "scripts/py",
    "工具/check.py": "scripts/check.py",
    "工具/pdf_tools.py": "scripts/pdf_tools.py",
    "工具/fonts.conf": "scripts/fonts.conf",
    "工具/LibreOffice-中文字体.command": "scripts/LibreOffice-中文字体.command",
    "工具/strip_watermark.py": "scripts/strip_watermark.py",
    "工具/xhs_grab.mjs": "scripts/xhs_grab.mjs",
    "工具/wx_grab.py": "scripts/wx_grab.py",
    "工具/warmup.py": "scripts/warmup.py",
    "工具/要求.json": "scripts/要求.json",
    "jiangyi/jy_builder.py": "scripts/jy_builder.py",
    "jiangyi/practice_style.py": "scripts/practice_style.py",
    "模板/01-标准模式讲义.docx": "references/模板-01-标准模式讲义.docx",
    "模板/02-标准模式批改.docx": "references/模板-02-标准模式批改.docx",
    "示例/02-示例-批改稿.docx": "references/示例-02-批改稿.docx",
    "技术要点-硬知识.md": "references/技术要点-硬知识.md",
    "技能包-README.md": "README.md",
}


def header(tag: str, day: str) -> str:
    return f"> 本副本导出自 {tag}，{day}；后续如有更新，以上游最新版为准。"


def stamp_md(path: pathlib.Path, tag: str, day: str):
    """把第一行的版本头换成当前版本（没有就在开头补一行）。"""
    text = path.read_text(encoding="utf-8")
    hdr = header(tag, day)
    lines = text.split("\n")
    if lines and lines[0].startswith("> 本副本导出自"):
        lines[0] = hdr
        text = "\n".join(lines)
    else:
        text = hdr + "\n\n" + text
    path.write_text(text, encoding="utf-8")


def build_skill_md(dest: pathlib.Path, tag: str, day: str):
    """仓库根 SKILL.md 是唯一来源：改写路径 + 换掉「这是仓库入口」那段 + 加版本头。"""
    text = (ROOT / "SKILL.md").read_text(encoding="utf-8")

    # 「本文件是仓库根的技能入口……」那段在包里不成立，整段删掉，版本头放到 frontmatter 之后
    text = re.sub(
        r"\*\*本文件是技能入口\*\*[^\n]*\n\n",
        "",
        text,
        count=1,
        flags=re.S,
    )
    hdr = f"<!-- 本副本导出自 {tag}，{day}；后续如有更新，以上游最新版为准。 -->\n"
    lines = text.split("\n")
    end = 1 + lines[1:].index("---")          # frontmatter 收尾的 ---
    lines.insert(end + 1, "\n" + hdr.rstrip())
    text = "\n".join(lines)

    # 仓库路径 → 包内路径
    for old, new in [
        ("`模板/01-标准模式讲义.docx`", "`references/模板-01-标准模式讲义.docx`"),
        ("`模板/02-标准模式批改.docx`", "`references/模板-02-标准模式批改.docx`"),
        ("`示例/02-示例-批改稿.docx`", "`references/示例-02-批改稿.docx`"),
        ("`技术要点.md`", "`references/技术要点-硬知识.md`"),
        ("规范/", "references/"),
        ("工具/", "scripts/"),
        ("jiangyi/", "scripts/"),
    ]:
        text = text.replace(old, new)

    # 边界那段：包里没有 git，隐私那条改成通用说法
    text = text.replace(
        "- **成品永不入 git**：`生成物/`、`原料/` 都被忽略，含学生作文原文，不许上传。",
        "- **成品与原料不外传**：`生成物/`、`原料/` 里有学生作文原文，不随包分发，也不上传到任何地方。",
    )

    # 边界那段：包里没有这几份维护文档
    text = re.sub(
        r"- 仓库里的 `变更日志\.md`[^\n]*\n",
        "- 包内**不含** `生成物/`、`原料/`、`变更日志.md`（版本史对上手没用）、`索引.md`（本文件就是导航）。\n",
        text,
        count=1,
    )

    (dest / "SKILL.md").write_text(text, encoding="utf-8")
    print("  SKILL.md 由仓库根生成")


def neutralize_paths(path: pathlib.Path):
    """规范里的仓库路径改成包内路径。

    技能包是给别的宿主用的，包内没有 `工具/` 和 `jiangyi/` 这两个目录——
    它们全被拍平到 `scripts/`。不换的话，规范里那些 `./工具/py …` 在包里跑不通。
    `jiangyi/` 只换两个真正进包的模块，01 里讲「不入库」的那段保持原样。
    """
    text = path.read_text(encoding="utf-8")
    for old, new in [
        ("工具/LibreOffice-中文字体.command", "scripts/LibreOffice-中文字体.command"),
        ("工具/strip_watermark.py", "scripts/strip_watermark.py"),
        ("工具/pdf_tools.py", "scripts/pdf_tools.py"),
        ("工具/xhs_grab.mjs", "scripts/xhs_grab.mjs"),
        ("工具/wx_grab.py", "scripts/wx_grab.py"),
        ("工具/warmup.py", "scripts/warmup.py"),
        ("工具/要求.json", "scripts/要求.json"),
        ("工具/check.py", "scripts/check.py"),
        ("工具/fonts.conf", "scripts/fonts.conf"),
        ("工具/py", "scripts/py"),
        ("jiangyi/jy_builder.py", "scripts/jy_builder.py"),
        ("jiangyi/practice_style.py", "scripts/practice_style.py"),
    ]:
        text = text.replace(old, new)
    # 包里没有 git：隐私与「回仓库改」两类说法都换成通用版
    text = text.replace(
        "两者都不入 git（`.gitignore` 已排除）。",
        "两者都不外传——里面有别人的原文。",
    )
    text = text.replace(
        "技能包 `references/` 里的副本只是快照，改规则一律回仓库改。",
        "技能包里的副本只是快照，改规则就改你手上这一份，并把改了什么记下来。",
    )

    # 01 §4 的「中间产物不入库」是仓库里的家务事，包里没有 git，换成通用说法
    text = re.sub(
        r"中间产物（一次性 build 脚本、文本 dump、patch 脚本）留在 `build/` 或 `jiangyi/` 子目录，"
        r"\*\*不入库\*\*（`\.gitignore` 已排除\s*\n\s*`/build/\*\.py`、`/jiangyi/build_\*\.py`）；"
        r"只有渲染层 `scripts/jy_builder\.py`、`scripts/practice_style\.py` 入库。",
        "中间产物（一次性 build 脚本、文本 dump、patch 脚本）自己找个临时目录放着就行，"
        "用完不必清理；只有渲染层 `scripts/jy_builder.py`、`scripts/practice_style.py` 是正式内容，要保留。",
        text,
    )
    path.write_text(text, encoding="utf-8")


def build(tag: str, day: str) -> pathlib.Path:
    check_deps_manifest()
    dest = OUT / pkg_name(day)
    if dest.exists():
        shutil.rmtree(dest)
    (dest / "references").mkdir(parents=True)
    (dest / "scripts").mkdir(parents=True)
    print(f"产出：{dest}")

    # 规则：规范/ 下全部 md
    for src in sorted((ROOT / "规范").glob("*.md")):
        dst = dest / "references" / src.name
        shutil.copy2(src, dst)
        neutralize_paths(dst)
        stamp_md(dst, tag, day)
        print(f"  规则 {src.name}")

    # 其余覆盖项
    for rel, inner in OVERLAY.items():
        src = ROOT / rel
        if not src.exists():
            sys.exit(f"缺源文件：{rel}")
        dst = dest / inner
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    (dest / "scripts/py").chmod(0o755)
    (dest / "scripts/warmup.py").chmod(0o755)
    (dest / "scripts/LibreOffice-中文字体.command").chmod(0o755)
    print(f"  覆盖 {len(OVERLAY)} 个脚本 / 模板")

    # 版本头
    stamp_md(dest / "references/技术要点-硬知识.md", tag, day)
    build_skill_md(dest, tag, day)
    return dest


def zipit(dest: pathlib.Path) -> pathlib.Path:
    """用 zipfile 打包——系统 zip 命令会丢中文名 UTF-8 标志位。"""
    out = dest.with_suffix(".zip")
    if out.exists():
        out.unlink()
    files = sorted(p for p in dest.rglob("*") if p.is_file())
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(dest.parent).as_posix())
    print(f"打包 {out.name}：{len(files)} 个文件，{out.stat().st_size / 1024:.0f} KB")
    return out


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    tag = args[0] if args else "v1.19"
    day = str(date.today())
    if "--zip-only" in sys.argv:
        dest = OUT / pkg_name(day)
    else:
        dest = build(tag, day)
    zipit(dest)
    if "--keep-dir" not in sys.argv:
        shutil.rmtree(dest)
        print(f"已删中间目录，只留 {dest.name}.zip")
    return 0


if __name__ == "__main__":
    sys.exit(main())
