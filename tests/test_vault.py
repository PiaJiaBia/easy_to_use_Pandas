"""Run against disposable local directories, never against the user's file list."""
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "panel"))
import vault
from files import FileManager, data_directory
from vault import Vault


@pytest.mark.parametrize("root", ["LOCALAPPDATA", "XDG_DATA_HOME"])
def test_data_directory_preserves_existing_library(tmp_path, monkeypatch, root):
    for name in ("DATALAB_DATA_DIR", "PANDALAB_DATA_DIR", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(root, str(tmp_path))
    current = tmp_path / "DataLab" / "data"
    legacy = tmp_path / "PandaLab" / "data"
    assert data_directory() == current
    assert not current.exists()

    original = Vault(legacy).save(pd.DataFrame({"x": [1]}), "旧版数据")
    assert data_directory() == legacy
    assert FileManager(data_directory()).entries() == [original]
    assert not current.exists()

    new = Vault(current).save(pd.DataFrame({"x": [2]}), "新版数据")
    assert data_directory() == current
    assert FileManager(data_directory()).entries() == [new]
    assert Vault(legacy).list() == [original]


def test_data_directory_override_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("DATALAB_DATA_DIR", raising=False)
    monkeypatch.setenv("PANDALAB_DATA_DIR", str(tmp_path / "old"))
    assert data_directory() == (tmp_path / "old").resolve()
    monkeypatch.setenv("DATALAB_DATA_DIR", str(tmp_path / "new"))
    assert data_directory() == (tmp_path / "new").resolve()


def test_original_and_saved_versions_are_independent(tmp_path):
    store = Vault(tmp_path)
    df = pd.DataFrame({"地区": ["甲", "乙", "乙"], "金额": [1, 2, 2]})
    raw = store.save(df, "金额.xlsx", kind="raw", book=b"workbook bytes",
                     sheets=["摘要", "明细"], sheet="明细")
    cleaned = df.drop_duplicates()
    child = store.save(cleaned, "去重", parent=raw["id"], note="删除重复行")
    opened = Vault(tmp_path)
    assert opened.list() == [child, raw]
    meta, result, book, sheets = opened.load(raw["id"])
    assert meta == raw and meta["sheet"] == "明细"
    assert sheets == ["摘要", "明细"] and book == b"workbook bytes"
    pd.testing.assert_frame_equal(result, df)
    result.iloc[0, 1] = 900
    pd.testing.assert_frame_equal(store.load(raw["id"])[1], df)
    renamed = opened.rename(child["id"], "已清洗")
    assert renamed == dict(child, name="已清洗")
    store.delete(raw["id"])
    assert opened.list() == [renamed]
    info, frame, book, sheets = opened.load(child["id"])
    assert info["parent"] == raw["id"] and info["note"] == "删除重复行"
    assert book is None and sheets == []
    pd.testing.assert_frame_equal(frame, cleaned)
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("SELECT id FROM snapshots").fetchall() == [(child["id"],)]
    for call in (store.load, store.delete, lambda x: store.rename(x, "已更名")):
        with pytest.raises(ValueError, match="找不到"):
            call(raw["id"])


def test_lossless_round_trip_including_repeated_columns(tmp_path):
    df = pd.DataFrame({
        "时间": pd.date_range("2025-02-01", periods=3, tz="Asia/Shanghai"),
        "类别": pd.Categorical(["甲", "乙", None], categories=["甲", "乙", "丙"], ordered=True),
        "整数": pd.array([2**61, None, 9], dtype="Int64"),
        "布尔": pd.array([True, None, False], dtype="boolean"),
        "原始对象": [{"a": [0, 3]}, (None, 9), "多行\n中文"],
    })
    df.index = pd.MultiIndex.from_tuples([("甲", 1), ("乙", 2), ("乙", 2)], names=["地区", "序号"])
    df.columns = pd.MultiIndex.from_arrays([["A", "A", "B", "B", "C"], [1, 1, 2, 2, 3]])
    df.attrs["备注"] = "版本说明"
    for i, source in enumerate([df, df.head(0), df.iloc[:, :0], pd.DataFrame()]):
        item = Vault(tmp_path).save(source, "数据 " + str(i))
        assert (item["rows"], item["cols"]) == source.shape
        restored = Vault(tmp_path).load(item["id"])[1]
        pd.testing.assert_frame_equal(restored, source)
        assert restored.attrs == source.attrs


def test_all_rows_and_large_cells_are_saved(tmp_path):
    frame = pd.DataFrame({"数值": range(12500), "文本": [""] * 12499 + ["长文本" * 5000]})
    store = Vault(tmp_path)
    entry = store.save(frame, "全部结果")
    pd.testing.assert_frame_equal(store.load(entry["id"])[1], frame)


def test_unique_names_and_conflicts(tmp_path):
    store = Vault(tmp_path)
    frame = pd.DataFrame({"x": [1]})
    first = store.save(frame, " Test.csv ", kind="raw")
    assert first["name"] == "Test.csv"
    with pytest.raises(ValueError, match="同名"):
        store.save(frame, "test.csv")
    second = store.save(frame, "Test.csv", kind="raw", unique=True)
    assert second["name"] == "Test (2).csv"
    with pytest.raises(ValueError, match="同名"):
        store.rename(second["id"], "TEST.CSV")
    assert store.list() == [second, first]
    assert store.rename(first["id"], "test.CSV")["name"] == "test.CSV"
    assert store.list()[0] == second


@pytest.mark.parametrize("name", ["", "   ", "../abc", r"..\xyz", ".", "C:数据", "abc\x00", "con.txt", "x"*256])
def test_bad_names_do_not_change_other_files(tmp_path, name):
    store = Vault(tmp_path)
    item = store.save(pd.DataFrame(), "合法")
    with pytest.raises(ValueError, match="文件名"):
        store.save(pd.DataFrame(), name)
    with pytest.raises(ValueError, match="文件名"):
        store.rename(item["id"], name)
    assert store.list() == [item]


def _write_simultaneously(path):
    return Vault(path).save(pd.DataFrame({"值": [1]}), "数据.csv", unique=True)


def test_two_processes_can_open_and_save(tmp_path):
    with ProcessPoolExecutor(max_workers=2) as pool:
        saved = list(pool.map(_write_simultaneously, [tmp_path] * 4))
    store = Vault(tmp_path)
    assert len(store.list()) == len({item["id"] for item in saved}) == 4
    assert sorted(item["name"] for item in saved) == sorted(
        ["数据.csv", "数据 (2).csv", "数据 (3).csv", "数据 (4).csv"])
    for item in saved:
        assert store.load(item["id"])[1].iloc[0, 0] == 1


def test_failure_does_not_leave_partial_records(tmp_path):
    store = Vault(tmp_path)
    first = store.save(pd.DataFrame(), "之前")
    with pytest.raises(ValueError, match="无法保存"):
        store.save(pd.DataFrame({"对象": [lambda: None]}), "不可保存")
    with closing(sqlite3.connect(store.path)) as db:
        db.execute("""CREATE TRIGGER interrupt BEFORE INSERT ON snapshots
                      BEGIN SELECT RAISE(ABORT, 'write failed'); END""")
    with pytest.raises(ValueError, match="无法访问"):
        store.save(pd.DataFrame(), "写入中断")
    assert Vault(tmp_path).list() == [first]


@pytest.mark.parametrize("tamper", [
    "UPDATE snapshots SET body=x'00' WHERE id=?",
    "UPDATE snapshots SET tag=zeroblob(32) WHERE id=?",
    "UPDATE entries SET info='{}' WHERE id=?",
    "DELETE FROM snapshots WHERE id=?",
])
def test_tampered_entry_is_rejected_before_pickle_load(tmp_path, monkeypatch, tamper):
    store = Vault(tmp_path)
    item = store.save(pd.DataFrame({"a": [1]}), "甲")
    other = store.save(pd.DataFrame({"a": [2]}), "乙")
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute(tamper, (item["id"],))
    restored = Vault(tmp_path)
    assert restored.load(other["id"])[1].iloc[0, 0] == 2
    monkeypatch.setattr(vault.pickle, "load", lambda *_: pytest.fail("读取了未经校验的数据"))
    with pytest.raises(ValueError, match="校验失败"):
        restored.load(item["id"])


@pytest.mark.parametrize("replacement", [None, b"wrong", bytes(32)])
def test_missing_or_bad_key_does_not_reset_data(tmp_path, replacement):
    store = Vault(tmp_path)
    item = store.save(pd.DataFrame({"数": [42]}), "有数据")
    path = tmp_path / "vault.key"
    original = path.read_bytes()
    if replacement is None:
        path.unlink()
    else:
        path.write_bytes(replacement)
    with pytest.raises(ValueError, match="密钥"):
        Vault(tmp_path)
    path.write_bytes(original)
    assert Vault(tmp_path).load(item["id"])[1].iloc[0, 0] == 42
