import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from messlint.cli import main, render_json, render_md, render_text
from messlint.engine import apply_plan, is_reserved_name, rename_plan, scan, suggest_name, undo_plan


def make(tmp, name, content="x"):
    p = tmp / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


def cats(rep):
    return {f.category for f in rep.findings}


def test_clean_folder_scores_100(tmp_path):
    make(tmp_path, "20261201-报价单-客户甲.xlsx")
    make(tmp_path, "20261202-合同-客户乙.pdf")
    rep = scan(tmp_path)
    assert rep.findings == [] and rep.score == 100 and rep.files == 2


def test_default_name_with_suggestion(tmp_path):
    make(tmp_path, "新建 Microsoft Excel 工作表.xlsx")
    rep = scan(tmp_path)
    f = [x for x in rep.findings if x.category == "默认名"][0]
    assert f.suggestion.endswith("-001.xlsx") and f.suggestion[:8].isdigit()


def test_version_chaos_and_multi_version(tmp_path):
    make(tmp_path, "报价单-最终版.xlsx")
    make(tmp_path, "报价单-副本.xlsx")
    make(tmp_path, "报价单.xlsx")
    rep = scan(tmp_path)
    assert "版本乱象" in cats(rep) and "疑似多版本" in cats(rep)


def test_copy_suffix_suggestion(tmp_path):
    p = make(tmp_path, "合同 (1).pdf")
    assert suggest_name(p, "demo", p.stat().st_mtime) == "合同.pdf"


def test_reserved_names_without_creating_files():
    # Windows forbids ordinary creation of these names; the pure check runs everywhere.
    for name in ("CON", "con.txt", "NUL.tar.gz", "COM1.txt", "LPT9", "COM¹.log", "LPT³.txt"):
        assert is_reserved_name(name), name
        p = Path(name)
        assert suggest_name(p, "demo", 0).startswith("_"), name
    for name in ("CONTRACT.txt", "COM10.txt", "LPT0.txt", "report.CON.txt", "com4-notes.txt"):
        assert not is_reserved_name(name), name


@pytest.mark.skipif(sys.platform == "win32", reason="Native Windows cannot create these files")
def test_illegal_and_reserved(tmp_path):
    make(tmp_path, "a:b?.txt")
    make(tmp_path, "CON.txt")
    make(tmp_path, "NUL.tar.gz")
    make(tmp_path, "COM¹.log")
    rep = scan(tmp_path)
    assert "非法字符" in cats(rep)
    findings = {Path(f.path).name: f.suggestion for f in rep.findings if f.category == "保留名"}
    assert findings == {"CON.txt": "_CON.txt", "NUL.tar.gz": "_NUL.tar.gz", "COM¹.log": "_COM¹.log"}


def test_temp_empty_and_no_ext(tmp_path):
    make(tmp_path, "~$报价单.xlsx")
    make(tmp_path, "空文件.txt", "")
    make(tmp_path, "说明")
    rep = scan(tmp_path)
    assert {"临时文件", "空文件", "无扩展名"} <= cats(rep)


def test_same_name_in_two_folders(tmp_path):
    make(tmp_path, "一月/报价单.xlsx")
    make(tmp_path, "二月/报价单.xlsx")
    assert "同名多处" in cats(scan(tmp_path))


def test_case_collision(tmp_path):
    make(tmp_path, "Report.txt")
    make(tmp_path, "report.txt")
    if len(list(tmp_path.iterdir())) == 2:  # case-sensitive fs only
        assert "大小写冲突" in cats(scan(tmp_path))


def test_empty_dir_and_hidden_skipped(tmp_path):
    (tmp_path / "空目录").mkdir()
    make(tmp_path, ".hidden.txt")
    rep = scan(tmp_path)
    assert "空文件夹" in cats(rep) and rep.files == 0
    assert scan(tmp_path, include_hidden=True).files == 1


def test_no_recursive(tmp_path):
    make(tmp_path, "sub/新建文本文档.txt")
    assert scan(tmp_path, recursive=False).files == 0
    assert scan(tmp_path).files == 1


def test_require_date(tmp_path):
    make(tmp_path, "报价单.xlsx")
    assert "无日期" not in cats(scan(tmp_path))
    assert "无日期" in cats(scan(tmp_path, require_date=True))


def test_long_path_warn(tmp_path):
    make(tmp_path, "a" * 60 + ".txt")
    assert "路径太长" in cats(scan(tmp_path, max_path=10))


def test_plan_never_collides(tmp_path):
    make(tmp_path, "合同.pdf")
    make(tmp_path, "合同 (1).pdf")
    plan = rename_plan(scan(tmp_path))
    # 合同.pdf already exists, so the plan must pick a free name instead of overwriting
    assert plan and all(not Path(i["to"]).exists() for i in plan)


def test_apply_and_undo_roundtrip(tmp_path):
    make(tmp_path, "新建文本文档.txt", "hello")
    plan = rename_plan(scan(tmp_path))
    done = apply_plan(plan)
    assert Path(done[0]["to"]).read_text(encoding="utf-8") == "hello"
    undo_plan(done)
    assert (tmp_path / "新建文本文档.txt").exists()


def test_apply_precheck_blocks_all(tmp_path):
    a = make(tmp_path, "a.txt")
    make(tmp_path, "b.txt")
    plan = [{"from": str(a), "to": str(tmp_path / "b.txt"), "reason": "x"}]
    try:
        apply_plan(plan)
        raise AssertionError("should have raised")
    except FileExistsError:
        assert a.exists()


def test_renderers(tmp_path):
    make(tmp_path, "报价单-最终版.xlsx")
    rep = scan(tmp_path)
    assert "健康分" in render_text(rep)
    assert "| 警告 |" in render_md(rep)
    data = json.loads(render_json(rep))
    assert data["files"] == 1 and data["findings"]


def test_cli_exit_codes(tmp_path, capsys):
    make(tmp_path, "20261201-报价单.xlsx")
    assert main([str(tmp_path)]) == 0
    make(tmp_path, "新建文本文档.txt")
    assert main([str(tmp_path)]) == 1
    assert main([str(tmp_path / "不存在")]) == 2


def test_cli_plan_csv(tmp_path):
    make(tmp_path, "新建文本文档.txt")
    out = tmp_path / "plan.csv"
    main([str(tmp_path), "--plan", str(out)])
    text = out.read_text(encoding="utf-8-sig")
    assert "原路径" in text and "新建文本文档" in text
    assert (tmp_path / "新建文本文档.txt").exists()  # plan does not rename


def test_cli_redirected_unicode_output(tmp_path):
    # Simulate a Windows runner with an English ANSI code page, even on Linux.
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    cmd = [sys.executable, "-m", "messlint"]
    repo = Path(__file__).resolve().parents[1]
    help_result = subprocess.run(cmd + ["--help"], cwd=repo, env=env, capture_output=True)
    assert help_result.returncode == 0
    assert "文件夹体检" in help_result.stdout.decode("utf-8")

    make(tmp_path, "20261201-合同.pdf")
    report = subprocess.run(cmd + [str(tmp_path), "--format", "json"],
                            cwd=repo, env=env, capture_output=True)
    assert report.returncode == 0
    data = json.loads(report.stdout.decode("utf-8"))
    assert data["files"] == 1 and "合同.pdf" in data["largest"][0]["path"]

    missing = subprocess.run(cmd + [str(tmp_path / "不存在")],
                             cwd=repo, env=env, capture_output=True)
    assert missing.returncode == 2
    assert "路径不存在" in missing.stderr.decode("utf-8")
