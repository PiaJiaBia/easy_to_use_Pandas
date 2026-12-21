"""Local, immutable DataFrame snapshots with a separate, mutable directory.

The private, per-user directory must never be taken from an upload. Pickle is
used for lossless pandas round trips, including object columns and MultiIndex.
Only locally generated snapshots are signed. Verify the record and its payload
before decompression or unpickling. This is integrity protection, not encryption
or a sandbox against a user who controls the key or runs arbitrary Python.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import gzip
import hmac
import io
import json
import os
from pathlib import Path
import pickle
import re
import secrets
import sqlite3
import unicodedata

import pandas as pd


_BROKEN = "这份数据已损坏或校验失败，无法打开。请从备份恢复或重新导入。"
_KEY_ERROR = "本机文件管理器的密钥缺失或不匹配，请恢复原来的 vault.key。"
_MISSING = "找不到这份数据，可能已在另一个窗口删除。请刷新文件列表。"


def _name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("请输入文件名。")
    text = unicodedata.normalize("NFC", value.strip())
    if len(text) > 255:
        raise ValueError("文件名不能超过 255 个字符。")
    if (text.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]', text)
            or re.match(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", text, re.I)):
        raise ValueError("文件名无效，请去掉特殊字符、路径或末尾的句点。")
    return text


class Vault:
    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.directory / "vault.sqlite3"
        with self._connection(write=True) as db:
            # Serialize first launch across app instances, including key creation.
            db.execute("CREATE TABLE IF NOT EXISTS settings (proof BLOB NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS entries (
                id TEXT PRIMARY KEY, name_key TEXT UNIQUE NOT NULL,
                info TEXT NOT NULL, tag BLOB NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS snapshots (
                id TEXT PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE,
                tag BLOB NOT NULL, body BLOB NOT NULL)""")
            key_file = self.directory / "vault.key"
            proof = db.execute("SELECT proof FROM settings").fetchone()
            if not key_file.exists():
                if proof or db.execute("SELECT 1 FROM entries LIMIT 1").fetchone():
                    raise ValueError(_KEY_ERROR)
                flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
                with os.fdopen(os.open(key_file, flags, 0o600), "wb") as out:
                    out.write(secrets.token_bytes(32))
                    out.flush()
                    os.fsync(out.fileno())
            self._key = key_file.read_bytes()
            if len(self._key) != 32:
                raise ValueError(_KEY_ERROR)
            # This v1 format identifier must remain stable across app renames.
            check = hmac.digest(self._key, b"PandaLab.vault.v1", "sha256")
            if proof is None:
                db.execute("INSERT INTO settings VALUES (?)", (check,))
            elif not isinstance(proof[0], bytes) or not hmac.compare_digest(check, proof[0]):
                raise ValueError(_KEY_ERROR)

    @contextmanager
    def _connection(self, write=False):
        try:
            with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA foreign_keys=ON")
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        except sqlite3.Error as exc:
            raise ValueError(f"无法访问本地文件库，请检查磁盘空间、访问权限和数据库完整性。{exc}") from exc

    def _tag(self, purpose, identifier, data):
        signer = hmac.new(self._key, purpose + identifier.encode("utf8") + b"\0", "sha256")
        signer.update(data)
        return signer.digest()

    def _metadata(self, row):
        if row is None:
            raise ValueError(_MISSING)
        identifier, info, tag = row
        if not (isinstance(info, str) and isinstance(tag, bytes)
                and hmac.compare_digest(tag, self._tag(b"info:", identifier, info.encode("utf8")))):
            raise ValueError(_BROKEN)
        return json.loads(info)

    def _encode(self, meta):
        text = json.dumps(meta, ensure_ascii=False)
        return text, self._tag(b"info:", meta["id"], text.encode("utf8"))

    def list(self) -> list[dict]:
        with self._connection() as db:
            return [self._metadata(row) for row in db.execute(
                "SELECT id, info, tag FROM entries ORDER BY rowid DESC")]

    @staticmethod
    def _available(db, name, unique, exclude=""):
        # Called under BEGIN IMMEDIATE so two windows cannot claim the same name.
        match = re.search(r"\.[A-Za-z0-9]{1,10}$", name)
        ext = match[0] if match else ""
        stem = name.removesuffix(ext)
        candidate, number = name, 1
        while db.execute("SELECT 1 FROM entries WHERE name_key=? AND id<>?",
                         (candidate.casefold(), exclude)).fetchone():
            if not unique:
                raise ValueError("已有同名文件，请换一个名字。")
            number += 1
            suffix = f" ({number}){ext}"
            candidate = stem[:255 - len(suffix)] + suffix
        return candidate

    def save(self, frame, name, *, kind="saved", parent=None, note="", book=None,
             sheet=None, sheets=None, unique=False) -> dict:
        name = _name(name)
        if not isinstance(frame, pd.DataFrame) or kind not in ("raw", "saved"):
            raise ValueError("请先生成可保存的数据表。")
        identifier = secrets.token_hex(16)
        # Compress before taking the write lock. Only the app creates the pickle.
        buf = io.BytesIO()
        try:
            with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=1) as out:
                pickle.dump((frame, book, list(sheets or [])), out, protocol=5)
        except Exception as exc:
            raise ValueError("这份数据包含无法保存的 Python 对象，请转换后重试。") from exc
        body = buf.getbuffer()
        tag = self._tag(b"body:", identifier, body)
        with self._connection(write=True) as db:
            name = self._available(db, name, unique)
            meta = dict(id=identifier, name=name, kind=kind, rows=len(frame), cols=len(frame.columns),
                        created=datetime.now(timezone.utc).isoformat(), parent=parent, note=note, sheet=sheet)
            db.execute("INSERT INTO entries VALUES (?,?,?,?)",
                       (identifier, name.casefold(), *self._encode(meta)))
            db.execute("INSERT INTO snapshots VALUES (?,?,?)", (identifier, tag, body))
        return meta

    def load(self, id):
        with self._connection() as db:
            row = db.execute("""SELECT e.id, e.info, e.tag, s.tag, s.body
                FROM entries e LEFT JOIN snapshots s ON e.id=s.id WHERE e.id=?""", (id,)).fetchone()
        if row is None:
            raise ValueError(_MISSING)
        meta = self._metadata(row[:3])
        tag, body = row[3:]
        if not (isinstance(body, bytes) and isinstance(tag, bytes)
                and hmac.compare_digest(tag, self._tag(b"body:", id, body))):
            raise ValueError(_BROKEN)
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(body), mode="rb") as src:
                frame, book, sheets = pickle.load(src)
        except Exception as exc:
            raise ValueError("无法恢复这份数据，请检查 Python 和 pandas 的版本。") from exc
        return meta, frame, book, sheets

    def rename(self, id, name) -> dict:
        name = _name(name)
        with self._connection(write=True) as db:
            meta = self._metadata(db.execute(
                "SELECT id, info, tag FROM entries WHERE id=?", (id,)).fetchone())
            meta["name"] = self._available(db, name, False, exclude=id)
            db.execute("UPDATE entries SET name_key=?, info=?, tag=? WHERE id=?",
                       (name.casefold(), *self._encode(meta), id))
        return meta

    def delete(self, id):
        with self._connection(write=True) as db:
            if not db.execute("DELETE FROM entries WHERE id=?", (id,)).rowcount:
                raise ValueError(_MISSING)
