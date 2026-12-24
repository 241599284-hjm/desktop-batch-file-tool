"""Tests for the GUI-free core of batch_file_tool (plan_* / apply_actions).

Everything runs in tmp_path; the bundled sample_data is never touched and
no Tkinter/display is involved.
"""

from pathlib import Path

import pytest

import batch_file_tool as tool


def make_files(folder: Path, names: list[str]) -> None:
    for name in names:
        (folder / name).write_text(f"content of {name}\n", encoding="utf-8")


# ---------------------------------------------------------------- rename

def test_rename_prefix_numbering_and_spaces(tmp_path):
    make_files(tmp_path, ["Copy of meeting notes.txt", "notes 2026-12-01.txt",
                          "photo_001.jpg"])
    plan = tool.plan_rename(tmp_path, prefix="project_", find=" ",
                            replace="_", numbering=True, extensions=(".txt",))
    assert [(a.source.name, a.dest.name, a.status) for a in plan] == [
        ("Copy of meeting notes.txt", "project_001_Copy_of_meeting_notes.txt", "ready"),
        ("notes 2026-12-01.txt", "project_002_notes_2026-12-01.txt", "ready"),
    ]  # .jpg is filtered out by extensions


def test_rename_dry_run_changes_nothing_then_apply_renames(tmp_path):
    make_files(tmp_path, ["a file.txt", "b file.txt"])
    plan = tool.plan_rename(tmp_path, find=" ", replace="_")

    preview = tool.apply_actions(plan, tmp_path, dry_run=True)
    assert preview.done == 0 and preview.errors == 0
    assert all(line.startswith("[PREVIEW]") for line in preview.lines[:-1])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a file.txt", "b file.txt"]

    result = tool.apply_actions(plan, tmp_path, dry_run=False)
    assert (result.done, result.skipped, result.errors) == (2, 0, 0)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a_file.txt", "b_file.txt"]


def test_rename_collision_gets_numeric_suffix_never_overwrites(tmp_path):
    # "a b.txt" -> "a_b.txt", but that name is already taken.
    make_files(tmp_path, ["a b.txt", "a_b.txt"])
    (tmp_path / "a_b.txt").write_text("original, must survive\n", encoding="utf-8")

    plan = tool.plan_rename(tmp_path, find=" ", replace="_")
    ready = [a for a in plan if a.status == "ready"]
    assert len(ready) == 1
    assert ready[0].dest.name == "a_b_1.txt"
    assert "suffix added" in ready[0].note

    result = tool.apply_actions(plan, tmp_path, dry_run=False)
    assert result.errors == 0
    assert (tmp_path / "a_b.txt").read_text(encoding="utf-8") == "original, must survive\n"
    assert (tmp_path / "a_b_1.txt").exists()


def test_rename_unchanged_name_is_skipped(tmp_path):
    make_files(tmp_path, ["already_fine.txt"])
    plan = tool.plan_rename(tmp_path, find=" ", replace="_")
    assert [(a.status, a.note) for a in plan] == [("skip", "name unchanged")]


def test_rename_requires_something_to_do(tmp_path):
    make_files(tmp_path, ["x.txt"])
    with pytest.raises(ValueError, match="Nothing to do"):
        tool.plan_rename(tmp_path)


def test_rename_rejects_illegal_characters(tmp_path):
    make_files(tmp_path, ["x.txt"])
    with pytest.raises(ValueError, match="not allowed"):
        tool.plan_rename(tmp_path, prefix="bad/name_")


def test_missing_folder_raises(tmp_path):
    with pytest.raises(ValueError, match="does not exist"):
        tool.plan_organize(tmp_path / "nope")


# -------------------------------------------------------------- organize

def test_organize_by_extension_including_uppercase_and_unknown(tmp_path):
    make_files(tmp_path, ["photo.jpg", "receipt.PDF", "sales.csv",
                          "backup.zip", "mystery.xyz", "script.py"])
    plan = tool.plan_organize(tmp_path)
    dests = {a.source.name: a.dest.relative_to(tmp_path).as_posix() for a in plan}
    assert dests == {
        "photo.jpg": "images/photo.jpg",
        "receipt.PDF": "documents/receipt.PDF",  # extension match is case-insensitive
        "sales.csv": "spreadsheets/sales.csv",
        "backup.zip": "archives/backup.zip",
        "mystery.xyz": "other/mystery.xyz",
        "script.py": "code/script.py",
    }

    result = tool.apply_actions(plan, tmp_path, dry_run=False)
    assert (result.done, result.errors) == (6, 0)
    assert (tmp_path / "images" / "photo.jpg").exists()
    assert not (tmp_path / "photo.jpg").exists()


def test_organize_collision_with_existing_file_in_subfolder(tmp_path):
    make_files(tmp_path, ["photo.jpg"])
    (tmp_path / "images").mkdir()
    (tmp_path / "images" / "photo.jpg").write_text("old photo\n", encoding="utf-8")

    plan = tool.plan_organize(tmp_path)
    assert plan[0].dest.name == "photo_1.jpg"

    tool.apply_actions(plan, tmp_path, dry_run=False)
    assert (tmp_path / "images" / "photo.jpg").read_text(encoding="utf-8") == "old photo\n"
    assert (tmp_path / "images" / "photo_1.jpg").exists()


def test_subfolders_are_never_touched(tmp_path):
    sub = tmp_path / "keep"
    sub.mkdir()
    (sub / "inner.txt").write_text("inner\n", encoding="utf-8")
    make_files(tmp_path, ["top.txt"])

    plan = tool.plan_organize(tmp_path)
    assert [a.source.name for a in plan] == ["top.txt"]
    tool.apply_actions(plan, tmp_path, dry_run=False)
    assert (sub / "inner.txt").exists()


# ------------------------------------------------------- encoding convert

def test_convert_gbk_csv_to_utf8(tmp_path):
    text = "姓名,城市\n张三,北京\n李四,上海\n"
    (tmp_path / "customers_gbk.csv").write_bytes(text.encode("gbk"))

    plan = tool.plan_convert_encoding(tmp_path, "gbk", "utf-8")
    assert len(plan) == 1 and plan[0].status == "ready"
    assert plan[0].dest == tmp_path / "converted_utf-8" / "customers_gbk.csv"

    result = tool.apply_actions(plan, tmp_path, dry_run=False)
    assert (result.done, result.errors) == (1, 0)
    converted = (tmp_path / "converted_utf-8" / "customers_gbk.csv")
    assert converted.read_bytes().decode("utf-8") == text
    # Original is left in place, still GBK.
    assert (tmp_path / "customers_gbk.csv").read_bytes() == text.encode("gbk")


def test_convert_undecodable_file_is_skipped_in_plan(tmp_path):
    # 0xFF is not valid UTF-8; planning must flag it instead of failing later.
    (tmp_path / "broken.csv").write_bytes(b"name\n\xff\xfe\n")
    plan = tool.plan_convert_encoding(tmp_path, "utf-8", "gbk")
    assert len(plan) == 1
    assert plan[0].status == "skip"
    assert "cannot decode" in plan[0].note

    result = tool.apply_actions(plan, tmp_path, dry_run=False)
    assert (result.done, result.skipped, result.errors) == (0, 1, 0)


def test_convert_in_place_keeps_backup(tmp_path):
    text = "姓名,城市\n张三,北京\n"
    src = tmp_path / "customers.csv"
    src.write_bytes(text.encode("gbk"))

    plan = tool.plan_convert_encoding(tmp_path, "gbk", "utf-8", in_place=True)
    result = tool.apply_actions(plan, tmp_path, dry_run=False)
    assert result.errors == 0
    assert src.read_bytes().decode("utf-8") == text
    assert (tmp_path / "customers.csv.bak").read_bytes() == text.encode("gbk")


def test_convert_rejects_same_or_unknown_encoding(tmp_path):
    make_files(tmp_path, ["a.csv"])
    with pytest.raises(ValueError, match="same"):
        tool.plan_convert_encoding(tmp_path, "utf-8", "utf8")
    with pytest.raises(ValueError, match="Unknown encoding"):
        tool.plan_convert_encoding(tmp_path, "not-an-encoding", "utf-8")


# ------------------------------------------------------------------- CLI

def test_cli_rename_preview_then_apply(tmp_path, capsys):
    make_files(tmp_path, ["my file.txt"])
    assert tool.cli_main(["rename", str(tmp_path),
                          "--find", " ", "--replace", "_"]) == 0
    out = capsys.readouterr().out
    assert "[PREVIEW] RENAME my file.txt -> my_file.txt" in out
    assert (tmp_path / "my file.txt").exists()  # preview changed nothing

    assert tool.cli_main(["rename", str(tmp_path), "--find", " ",
                          "--replace", "_", "--apply"]) == 0
    assert (tmp_path / "my_file.txt").exists()


def test_cli_bad_folder_returns_exit_code_2(tmp_path, capsys):
    assert tool.cli_main(["organize", str(tmp_path / "missing")]) == 2
    assert "Error:" in capsys.readouterr().err


def test_create_sample_data_shape(tmp_path):
    dest = tool.create_sample_data(tmp_path / "sample")
    names = {p.name for p in dest.iterdir()}
    assert "meeting notes (1).txt" in names          # duplicate suffix
    assert "Copy of meeting notes.txt" in names      # spaces + "Copy of"
    assert "receipt_2026-12-02.PDF" in names         # uppercase extension
    gbk = (dest / "customers_gbk.csv").read_bytes().decode("gbk")
    assert gbk.splitlines()[0] == "姓名,城市,备注"
