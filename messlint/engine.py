"""MessLint engine: audit a folder for naming mess. Stdlib only, read-only by default."""
from __future__ import annotations

import os
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{prefix}{i}" for prefix in ("COM", "LPT") for i in "123456789¹²³"}
ILLEGAL = set('<>:"/\\|?*')
DEFAULT_STEM = re.compile(
    r"^(新建|未命名|无标题|untitled|new\s*(file|document|folder)|document|新建文本文档|新建文件夹|新建\s*microsoft)",
    re.I,
)
VERSION_CHAOS = re.compile(
    r"(最终版|终版|定稿版|最新版|最后版|改后|修改后|修订版|final|latest|副本|copy\s*(\(\d+\))?|\(\d+\)\s*$|（\d+）\s*$)",
    re.I,
)
COPY_SUFFIX = re.compile(r"(\s*[-_ ]?(副本|copy)(\s*\(\d+\))?|\s*\(\d+\)|\s*（\d+）)\s*$", re.I)
TEMP_NAMES = {"thumbs.db", ".ds_store", "desktop.ini"}
TEMP_SUFFIX = {".tmp", ".temp", ".bak", ".swp", ".part", ".crdownload"}
DATE_RE = re.compile(r"(20\d{2}[-_./]?\d{1,2}[-_./]?\d{1,2}|20\d{6})")
SKIP_DIRS = {".git", ".svn", "__pycache__", "node_modules", ".idea", ".vscode"}
OFFICE_EXT = {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".pdf"}


@dataclass
class Finding:
    level: str  # error | warn | info
    category: str
    path: str
    message: str
    suggestion: str = ""


@dataclass
class Report:
    root: str
    files: int = 0
    dirs: int = 0
    total_bytes: int = 0
    findings: list[Finding] = field(default_factory=list)
    extensions: Counter = field(default_factory=Counter)
    largest: list[tuple[int, str]] = field(default_factory=list)

    @property
    def counts(self) -> Counter:
        return Counter(f.level for f in self.findings)

    @property
    def score(self) -> int:
        c = self.counts
        return max(0, round(100 - c["error"] * 5 - c["warn"] * 2 - c["info"] * 0.5))


def is_reserved_name(name: str) -> bool:
    """Windows device names remain reserved even with one or more extensions."""
    return name.split(".", 1)[0].rstrip(" ").upper() in RESERVED


def _clean_stem(stem: str) -> str:
    s = "".join("-" if ch in ILLEGAL or ord(ch) < 32 else ch for ch in stem)
    s = COPY_SUFFIX.sub("", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    if is_reserved_name(s):
        s = "_" + s
    return s


def suggest_name(path: Path, parent_name: str, mtime: float, index: int = 1) -> str:
    """Mechanical, safe suggestion only; '' means a human must decide."""
    stem, ext = path.stem, path.suffix
    if DEFAULT_STEM.match(stem.strip()):
        date = datetime.fromtimestamp(mtime).strftime("%Y%m%d")
        base = _clean_stem(parent_name) or "文件"
        return f"{date}-{base}-{index:03d}{ext.lower()}"
    cleaned = _clean_stem(stem)
    if not cleaned:
        return ""
    candidate = cleaned + ext.lower()
    return candidate if candidate != path.name else ""


def _norm_stem(stem: str) -> str:
    s = unicodedata.normalize("NFKC", stem).lower()
    s = VERSION_CHAOS.sub("", s)
    s = re.sub(r"[-_ ]?v\d+(\.\d+)?$", "", s)
    s = DATE_RE.sub("", s)
    return re.sub(r"[\s\-_()（）\[\]]+", "", s)


def scan(root: Path, recursive: bool = True, include_hidden: bool = False,
         max_path: int = 240, require_date: bool = False) -> Report:
    root = root.expanduser()
    rep = Report(root=str(root))
    entries: list[tuple[Path, bool, int, float]] = []  # path, is_dir, size, mtime

    def walk(d: Path) -> None:
        try:
            children = sorted(d.iterdir(), key=lambda p: p.name.lower())
        except OSError as e:
            rep.findings.append(Finding("error", "无法读取", str(d), f"读不了这个文件夹：{e.strerror or e}"))
            return
        if d != root and not children:
            rep.findings.append(Finding("info", "空文件夹", str(d), "空文件夹，归档时容易误以为漏了文件"))
        for p in children:
            if p.is_symlink():
                rep.findings.append(Finding("info", "符号链接", str(p), "符号链接（快捷方式式指向），打包/拷贝时容易失效，未跟随检查"))
                continue
            if not include_hidden and p.name.startswith(".") and p.name not in TEMP_NAMES:
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            is_dir = p.is_dir()
            entries.append((p, is_dir, 0 if is_dir else st.st_size, st.st_mtime))
            if is_dir and recursive and p.name not in SKIP_DIRS:
                walk(p)

    if root.is_file():
        st = root.stat()
        entries.append((root, False, st.st_size, st.st_mtime))
    else:
        walk(root)

    default_counter: Counter = Counter()
    by_basename: dict[str, list[Path]] = defaultdict(list)
    by_norm: dict[tuple[str, str], list[Path]] = defaultdict(list)
    by_dir_lower: dict[tuple[str, str], list[Path]] = defaultdict(list)

    for p, is_dir, size, mtime in entries:
        if is_dir:
            rep.dirs += 1
        else:
            rep.files += 1
            rep.total_bytes += size
            rep.extensions[p.suffix.lower() or "(无扩展名)"] += 1
            rep.largest.append((size, str(p)))
            by_basename[p.name.lower()].append(p)
            by_norm[(str(p.parent), _norm_stem(p.stem) + p.suffix.lower())].append(p)
        by_dir_lower[(str(p.parent), p.name.lower())].append(p)

        name, stem = p.name, p.stem
        rel = str(p)
        illegal = sorted({c for c in name if c in ILLEGAL or ord(c) < 32})
        if illegal:
            rep.findings.append(Finding("error", "非法字符", rel,
                f"含 Windows 不允许的字符 {' '.join(illegal)}，发给别人/拷到 Windows 会失败",
                suggest_name(p, p.parent.name, mtime)))
        if is_reserved_name(name):
            rep.findings.append(Finding("error", "保留名", rel,
                f"“{name}”含 Windows 保留名，Windows 上建不了/打不开",
                suggest_name(p, p.parent.name, mtime)))
        if name != name.strip() or name.endswith("."):
            rep.findings.append(Finding("error", "首尾空格或点", rel,
                "文件名首尾有空格或以点结尾，Windows 会悄悄改名、同步盘容易对不上",
                suggest_name(p, p.parent.name, mtime)))
        if len(name.encode("utf-8")) > 255:
            rep.findings.append(Finding("error", "名字太长", rel, "单个文件名超过 255 字节，多数文件系统存不下"))
        elif len(name) > 80:
            rep.findings.append(Finding("info", "名字偏长", rel, f"文件名 {len(name)} 个字符，转发/归档时难认，建议控制在 80 字内"))
        if len(rel) > max_path:
            rep.findings.append(Finding("warn", "路径太长", rel,
                f"完整路径 {len(rel)} 个字符（阈值 {max_path}），Windows 旧程序/解压时容易报错"))
        if not is_dir:
            if DEFAULT_STEM.match(stem.strip()):
                default_counter[str(p.parent)] += 1
                rep.findings.append(Finding("warn", "默认名", rel,
                    "还是系统默认名（新建/未命名/无标题），过几天就认不出是什么",
                    suggest_name(p, p.parent.name, mtime, default_counter[str(p.parent)])))
            elif VERSION_CHAOS.search(stem):
                # “副本/(1)”可机械去掉；“最终版”哪份为准只能人工确认，不给建议名
                sug = suggest_name(p, p.parent.name, mtime) if COPY_SUFFIX.search(stem) else ""
                rep.findings.append(Finding("warn", "版本乱象", rel,
                    "名字带“最终版/副本/(1)”之类，到底哪份是准的？建议人工确认后只留一份带日期和版本号的", sug))
            if name.lower() in TEMP_NAMES or name.startswith("~$") or p.suffix.lower() in TEMP_SUFFIX:
                rep.findings.append(Finding("warn", "临时文件", rel, "临时/锁文件，一般可删；发压缩包前尤其要清掉"))
            if size == 0:
                rep.findings.append(Finding("warn", "空文件", rel, "0 字节空文件，可能是保存失败或占位，别当正式文件发出去"))
            if not p.suffix:
                rep.findings.append(Finding("info", "无扩展名", rel, "没有扩展名，别人打不开也不知道用什么打开"))
            if require_date and p.suffix.lower() in OFFICE_EXT and not DATE_RE.search(stem):
                rep.findings.append(Finding("info", "无日期", rel, "办公文档名里没有日期，归档后分不清新旧（--require-date 开启时检查）"))
            if "  " in name or name.count(" ") >= 3:
                rep.findings.append(Finding("info", "空格过多", rel, "空格过多/连续空格，搜索和脚本处理容易出错",
                    suggest_name(p, p.parent.name, mtime)))

    for lower, paths in sorted(by_basename.items()):
        dirs = {str(p.parent) for p in paths}
        if len(paths) > 1 and len(dirs) > 1:
            rep.findings.append(Finding("warn", "同名多处", paths[0].name,
                f"同名文件散落在 {len(dirs)} 个文件夹，容易发错版本：" + "；".join(str(p) for p in paths)))
    for (parent, norm), paths in sorted(by_norm.items()):
        if len(paths) > 1 and len({p.name for p in paths}) > 1 and norm.strip("."):
            rep.findings.append(Finding("warn", "疑似多版本", parent,
                "疑似同一文件的多个版本（只差最终版/副本/日期/版本号），请确认哪份为准：" +
                "；".join(p.name for p in paths)))
    for (parent, lower), paths in sorted(by_dir_lower.items()):
        if len(paths) > 1 and len({p.name for p in paths}) > 1:
            rep.findings.append(Finding("error", "大小写冲突", parent,
                "同一文件夹里有只差大小写的名字，Windows/macOS 上会互相覆盖：" +
                "；".join(p.name for p in paths)))

    rep.largest = sorted(rep.largest, reverse=True)[:5]
    order = {"error": 0, "warn": 1, "info": 2}
    rep.findings.sort(key=lambda f: (order[f.level], f.category, f.path))
    return rep


def rename_plan(rep: Report) -> list[dict]:
    """Deduplicated mechanical rename plan; targets never collide with existing names."""
    plan, taken = [], set()
    for f in rep.findings:
        if not f.suggestion:
            continue
        src = Path(f.path)
        if not src.is_file() or any(x["from"] == str(src) for x in plan):
            continue
        dst = src.with_name(f.suggestion)
        n = 2
        while (dst.exists() and dst != src) or str(dst).lower() in taken:
            dst = src.with_name(f"{Path(f.suggestion).stem}-{n}{Path(f.suggestion).suffix}")
            n += 1
        taken.add(str(dst).lower())
        plan.append({"from": str(src), "to": str(dst), "reason": f.category})
    return plan


def apply_plan(plan: list[dict]) -> list[dict]:
    for item in plan:  # precheck everything before touching anything
        src, dst = Path(item["from"]), Path(item["to"])
        if not src.is_file():
            raise FileNotFoundError(f"源文件不存在，未执行任何改名：{src}")
        if dst.exists():
            raise FileExistsError(f"目标已存在，未执行任何改名：{dst}")
    done = []
    for item in plan:
        os.rename(item["from"], item["to"])
        done.append(item)
    return done


def undo_plan(plan: list[dict]) -> list[dict]:
    for item in plan:
        if not Path(item["to"]).is_file():
            raise FileNotFoundError(f"改名后的文件不存在，未撤销任何一项：{item['to']}")
        if Path(item["from"]).exists():
            raise FileExistsError(f"原名已被占用，未撤销任何一项：{item['from']}")
    done = []
    for item in reversed(plan):
        os.rename(item["to"], item["from"])
        done.append(item)
    return done


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"
