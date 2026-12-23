"""MessLint CLI. Default is read-only: it reports, it does not rename."""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

from . import __version__
from .engine import Report, apply_plan, human_size, rename_plan, scan, undo_plan

ICON = {"error": "✘", "warn": "⚠", "info": "·"}
LABEL = {"error": "错误", "warn": "警告", "info": "提示"}


def render_text(rep: Report) -> str:
    c = rep.counts
    lines = [
        f"MessLint 文件夹体检：{rep.root}",
        f"文件 {rep.files} 个 · 文件夹 {rep.dirs} 个 · 共 {human_size(rep.total_bytes)} · 健康分 {rep.score}/100",
        f"错误 {c['error']} · 警告 {c['warn']} · 提示 {c['info']}",
        "",
    ]
    if not rep.findings:
        lines.append("没发现命名问题，这个文件夹很整齐。")
    for f in rep.findings:
        lines.append(f"{ICON[f.level]} [{LABEL[f.level]}·{f.category}] {f.path}")
        lines.append(f"    {f.message}")
        if f.suggestion:
            lines.append(f"    建议改名为：{f.suggestion}（默认不改，加 --plan 出清单、--apply 才真改）")
    if rep.extensions:
        lines += ["", "文件类型：" + "、".join(f"{k}×{v}" for k, v in rep.extensions.most_common(8))]
    if rep.largest and rep.largest[0][0] > 0:
        lines += ["最大的文件："] + [f"  {human_size(s)}  {p}" for s, p in rep.largest]
    return "\n".join(lines) + "\n"


def render_md(rep: Report) -> str:
    c = rep.counts
    lines = [f"# MessLint 文件夹体检报告", "",
             f"- 路径：`{rep.root}`",
             f"- 文件 {rep.files} 个 · 文件夹 {rep.dirs} 个 · 共 {human_size(rep.total_bytes)} · 健康分 **{rep.score}/100**",
             f"- 错误 {c['error']} · 警告 {c['warn']} · 提示 {c['info']}", ""]
    if not rep.findings:
        lines.append("没发现命名问题，这个文件夹很整齐。")
    else:
        lines += ["| 级别 | 类别 | 路径 | 说明 | 建议名 |", "|---|---|---|---|---|"]
        for f in rep.findings:
            esc = lambda s: s.replace("|", "\\|")
            lines.append(f"| {LABEL[f.level]} | {f.category} | `{esc(f.path)}` | {esc(f.message)} | {esc(f.suggestion)} |")
    return "\n".join(lines) + "\n"


def render_json(rep: Report) -> str:
    return json.dumps({
        "root": rep.root, "files": rep.files, "dirs": rep.dirs,
        "total_bytes": rep.total_bytes, "score": rep.score,
        "counts": dict(rep.counts),
        "findings": [vars(f) for f in rep.findings],
        "extensions": dict(rep.extensions.most_common()),
        "largest": [{"bytes": s, "path": p} for s, p in rep.largest],
    }, ensure_ascii=False, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        # Redirected Windows streams may default to a legacy code page that
        # cannot encode our Chinese help and reports. Keep terminal encoding
        # intact; make redirected CLI output consistently UTF-8.
        for stream in (sys.stdout, sys.stderr):
            if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    ap = argparse.ArgumentParser(prog="messlint", description="MessLint 文件夹体检：查最终版/副本/默认名/同名多处/非法字符，只读报告，默认不改任何文件")
    ap.add_argument("path", nargs="?", default=".", help="要体检的文件夹（或单个文件），默认当前目录")
    ap.add_argument("--format", choices=["text", "md", "json"], default="text")
    ap.add_argument("-o", "--output", help="把报告写到文件而不是屏幕")
    ap.add_argument("--no-recursive", action="store_true", help="只看第一层，不进子文件夹")
    ap.add_argument("--include-hidden", action="store_true", help="连隐藏文件一起查")
    ap.add_argument("--require-date", action="store_true", help="办公文档名里没日期也提示")
    ap.add_argument("--max-path", type=int, default=240, help="路径长度警告阈值（默认 240）")
    ap.add_argument("--plan", metavar="CSV", help="把可机械修正的改名清单写成 CSV（不执行）")
    ap.add_argument("--apply", action="store_true", help="真的执行机械改名（先全量预检，目标存在就整批不执行）")
    ap.add_argument("--journal", default="messlint-journal.json", help="--apply 的撤销日志路径")
    ap.add_argument("--undo", metavar="JOURNAL", help="按撤销日志把改名改回去")
    ap.add_argument("--version", action="version", version=f"messlint {__version__}")
    args = ap.parse_args(argv)

    if args.undo:
        try:
            plan = json.loads(Path(args.undo).read_text(encoding="utf-8"))
            done = undo_plan(plan)
        except (OSError, ValueError) as e:
            print(f"撤销失败：{e}", file=sys.stderr)
            return 2
        print(f"已撤销 {len(done)} 项改名。")
        return 0

    root = Path(args.path)
    if not root.exists():
        print(f"路径不存在：{root}", file=sys.stderr)
        return 2
    rep = scan(root, recursive=not args.no_recursive, include_hidden=args.include_hidden,
               max_path=args.max_path, require_date=args.require_date)
    out = {"text": render_text, "md": render_md, "json": render_json}[args.format](rep)
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
        print(f"报告已写到 {args.output}（健康分 {rep.score}/100）")
    else:
        sys.stdout.write(out)

    plan = rename_plan(rep)
    if args.plan:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["原路径", "建议新路径", "原因"])
        for item in plan:
            w.writerow([item["from"], item["to"], item["reason"]])
        Path(args.plan).write_text(buf.getvalue(), encoding="utf-8-sig")
        print(f"改名清单已写到 {args.plan}（{len(plan)} 项，未执行）")
    if args.apply:
        if not plan:
            print("没有可机械执行的改名项。")
        else:
            try:
                done = apply_plan(plan)
            except OSError as e:
                print(f"改名未执行：{e}", file=sys.stderr)
                return 2
            Path(args.journal).write_text(json.dumps(done, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"已改名 {len(done)} 项，撤销日志：{args.journal}（messlint --undo {args.journal} 可改回）")
    return 1 if rep.counts["error"] or rep.counts["warn"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
