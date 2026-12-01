#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""装完技能后跑一次，把能自动装的依赖一次装齐；之后来原料直接干活，不用等。

    ./工具/py 工具/warmup.py            # 装 + 探，最后打印一行摘要
    ./工具/py 工具/warmup.py --check    # 只探不装（看现状）

为什么要有这个：`工具/py` 是懒安装——第一次 import 失败才现装。懒安装本身没错，
但在 IM 里，用户发完卷子正在等，这时候现装 10 秒、或者现下依赖源，就是让人干等。
装完之后立刻预热一次，把这段等待挪到"还没人用"的时候。

三条约束（用户 2026-12-02 定："国内网络，必须有国内镜像兜底，版本号不用太严格"）：
1. **镜像兜底**：清华 → 阿里 → 腾讯 → 官方源，逐个试。国内线路优先，官方源只当最后一条。
2. **版本不严格**：只有会改 API 的包钉版本（pymupdf）。钉死的版本镜像上万一没有，
   自动退到"任意可用版本"，而不是卡死。可用性记录在 `.venv/依赖记录.json`。
3. **不代装重东西**：LibreOffice（806 MB）、Node、chromium 一律只探测只提示，
   不下载、不 sudo、不改全局 pip.conf。

退出码：0 = 核心功能可用（docx / PDF 都能做）；1 = 有东西没装上，但已降级提示。
"""
import importlib
import json
import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = ROOT / ".venv" / "bin" / "python"
VENV = ROOT / ".venv"
RECORD = VENV / "依赖记录.json"

MIRRORS = [
    ("清华", "https://pypi.tuna.tsinghua.edu.cn/simple"),
    ("阿里", "https://mirrors.aliyun.com/pypi/simple"),
    ("腾讯", "https://mirrors.cloud.tencent.com/pypi/simple"),
    ("官方", "https://pypi.org/simple"),
]

# 与 工具/py 的 DEPS 保持一致；这里额外带上可选包
REQUIRED = ["python-docx", "pymupdf==1.24.14"]
OPTIONAL = ["lxml", "pillow"]

# 包名 → import 名（探测用）
IMPORT_NAME = {
    "python-docx": "docx",
    "pymupdf": "fitz",
    "lxml": "lxml",
    "pillow": "PIL",
}

CHROMIUM_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/microsoft-edge",
    "/snap/bin/chromium",
]


def importable(name):
    try:
        importlib.import_module(IMPORT_NAME.get(name, name.replace("-", "_")))
        return True
    except Exception:
        return False


def missing(names):
    return [n for n in names if not importable(n.split("==")[0])]


def playwright_shell():
    """playwright 缓存里的 headless shell（本机 04 规范一直用的那个）。"""
    base = pathlib.Path.home() / "Library" / "Caches" / "ms-playwright"
    if not base.is_dir():
        base = pathlib.Path.home() / ".cache" / "ms-playwright"
    if not base.is_dir():
        return None
    hits = sorted(base.glob("chromium_headless_shell-*/**/chrome-headless-shell"), reverse=True)
    hits += sorted(base.glob("chromium_headless_shell-*/**/chrome-headless-shell.exe"), reverse=True)
    return hits[0] if hits else None


def find_chromium():
    """返回 (路径, 来源说明)。只探测，不下载。"""
    p = playwright_shell()
    if p:
        return str(p), "playwright 缓存"
    for c in CHROMIUM_CANDIDATES:
        if pathlib.Path(c).is_file() and os.access(c, os.X_OK):
            return c, "系统已装"
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "chrome-headless-shell"):
        w = shutil.which(name)
        if w:
            return w, "PATH"
    return None, ""


def pip_install(names, allow_unpinned):
    """按镜像顺序装；只有预编译包。返回 (成功?, 用到的源)。"""
    if not names:
        return True, None
    pkgs = list(names)
    if allow_unpinned:
        add = [n.split("==")[0] for n in names if "==" in n]
        if add:
            pkgs = add + [n for n in names if "==" not in n]
    for label, url in MIRRORS:
        try:
            r = subprocess.run(
                [str(PY), "-m", "pip", "install", "-q", "--disable-pip-version-check",
                 "--timeout", "12", "--retries", "1", "--only-binary=:all:",
                 "-i", url, *pkgs],
                capture_output=True, text=True, timeout=180,
            )
        except subprocess.TimeoutExpired:
            print(f"  {label}：超时，换下一个")
            continue
        if r.returncode == 0:
            return True, label
        tail = (r.stderr or "").strip().splitlines()
        print(f"  {label}：失败（{tail[-1][:120] if tail else '未知'}），换下一个")
    return False, None


def main():
    check_only = "--check" in sys.argv
    if not PY.exists():
        if check_only:
            print("还没建过 .venv，先跑一次 ./工具/py -c \"import docx\" 就会自建。")
            return 1
        print("还没建过 .venv。先跑：./工具/py 工具/warmup.py（会自动建）")
        # 引导：用 工具/py 自建环境
        subprocess.run([str(ROOT / "工具" / "py"), "-c", "import docx, pymupdf"], check=False)
        if not PY.exists():
            print("建环境失败，见上面的输出。")
            return 1

    problems = []
    record = {"python": {}, "mirror": None}

    # ---- 1) 两件核心包：没有它俩什么都做不了 ----
    miss = missing(REQUIRED)
    if miss:
        if check_only:
            print(f"缺核心依赖：{', '.join(miss)}（跑 ./工具/py 工具/warmup.py 会装）")
            problems.append("python")
        else:
            print(f"装核心依赖：{', '.join(miss)}")
            ok, src = pip_install(miss, allow_unpinned=False)
            if not ok:
                print("  钉版本装不上，退到任意可用版本")
                ok, src = pip_install(miss, allow_unpinned=True)
            if ok:
                record["mirror"] = src
            else:
                problems.append("python")
            if missing(REQUIRED):
                problems.append("python")

    # ---- 2) 可选包：失败不报错，只是慢一点 ----
    opt_miss = missing(OPTIONAL)
    if opt_miss and not check_only:
        print(f"装可选依赖：{', '.join(opt_miss)}")
        pip_install(opt_miss, allow_unpinned=True)

    # ---- 记录已装版本：不管是不是这次装的，都写进去 ----
    # 为什么每次写：agent 要知道"这台机器上到底什么版本能用"。钉死的版本镜像上没有、
    # 退到了更新版本时要留痕，否则下次有人照规范写死版本又会踩一次。
    for n in REQUIRED + OPTIONAL:
        base = n.split("==")[0]
        if importable(base):
            want = n.split("==")[1] if "==" in n else None
            have = installed_version(base)
            if want and have != want:
                record.setdefault("降级", {})[base] = f"规范写 {want}，实际 {have}"
            record["python"][base] = have

    # ---- 3) 需要 JS 渲染的页面 / 小红书截包：要有 chromium ----
    chrome, how = find_chromium()
    node = shutil.which("node")
    node_ok = False
    if node:
        try:
            v = subprocess.run([node, "-v"], capture_output=True, text=True, timeout=10).stdout.strip()
            major = int(v.lstrip("v").split(".")[0])
            node_ok = major >= 22
            record["node"] = v
        except Exception:
            node_ok = False
    if chrome:
        record["chromium"] = {"path": chrome, "from": how}
    if node and node_ok:
        record["chromium_launch"] = launch_hint(chrome)

    # ---- 4) LibreOffice：只提示 ----
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    record["soffice"] = soffice or None

    # ---- 记录：给 agent 看的"到底有哪些包、能用什么版本" ----
    try:
        VENV.mkdir(parents=True, exist_ok=True)
        RECORD.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass

    # ---- 摘要：一行说完，别让 agent 再去逐项探 ----
    core = "可用" if not problems else "不完整"
    print()
    print(f"[预热] 核心功能：{core}"
          + (f"（依赖源：{record['mirror']}）" if record.get("mirror") else ""))
    if record.get("python"):
        print("  Python 包：" + "、".join(f"{k} {v}" for k, v in record["python"].items()))
    if chrome:
        print(f"  无头浏览器：已就绪（{how}）")
    else:
        print("  无头浏览器：未找到 → 小红书取卷、要 JS 渲染的页面暂不可用。"
              "装一个系统 Chrome，或让宿主装 playwright chromium；不代装。")
    if not node:
        print("  Node：未装 → 同上不可用（要 22+）")
    elif not node_ok:
        print(f"  Node：{record.get('node')} 版本偏低 → 要 22+")
    if soffice:
        print("  LibreOffice：已就绪（Word 转 PDF 可用）")
    else:
        print("  LibreOffice：未装 → Word 转 PDF 不可用，其余不受影响。需要时让用户在 Word 里另存为 PDF，"
              "或按 SKILL.md 给镜像地址自行安装。")
    print(f"  探测结果已写入：{RECORD if ROOT not in RECORD.parents else RECORD.relative_to(ROOT)}")

    if problems:
        print()
        print("核心依赖没装齐。两种可能：这台机器连不上任何 PyPI 源，或者没有可用的 Python 3。")
        print("→ 说清楚卡在哪一步，不要静默降级；换网或装好 Python 后重跑一次本脚本。")
        return 1
    return 0


def installed_version(name):
    try:
        r = subprocess.run([str(PY), "-m", "pip", "show", name],
                           capture_output=True, text=True, timeout=30)
        for line in r.stdout.splitlines():
            if line.lower().startswith("version:"):
                return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return "?"


def launch_hint(chrome):
    """给 agent 一行能直接用的启动命令，免得每次现拼。"""
    if not chrome:
        return None
    return (f'"{chrome}" --remote-debugging-port=9333 --no-sandbox --disable-gpu '
            f'--headless --user-data-dir=/tmp/chprof')


if __name__ == "__main__":
    sys.exit(main())
