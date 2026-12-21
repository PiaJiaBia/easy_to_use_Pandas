"""Bridge the local file manager and the active Python worker."""
import os
from pathlib import Path

from vault import Vault


def data_directory():
    override = os.environ.get("DATALAB_DATA_DIR") or os.environ.get("PANDALAB_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    root = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    base = Path(root) if root else Path.home() / ".local" / "share"
    current = base / "DataLab" / "data"
    legacy = base / "PandaLab" / "data"
    # Reuse the original database and key in place, even with older windows open.
    if not (current / "vault.sqlite3").is_file() and (legacy / "vault.sqlite3").is_file():
        return legacy
    return current


class FileManager:
    def __init__(self, directory):
        self.directory = directory
        self._vault = None

    @property
    def vault(self):
        # Defer storage creation until the first write. A damaged or read-only
        # store must not prevent an in-memory session from starting.
        if self._vault is None:
            self._vault = Vault(self.directory)
        return self._vault

    def entries(self):
        if not self.directory.exists():
            return []
        return self.vault.list()

    def state(self, engine):
        data = dict(sourceId=engine.source_id, secondaryId=engine.secondary_id)
        try:
            data["files"] = self.entries()
        except Exception as exc:
            data.update(files=[], fileError=str(exc))
        return data

    def import_source(self, engine, filename, data, second=False):
        frame, sheets, sheet = engine.import_source(filename, data, second=second)
        item = self.vault.save(frame, Path(filename).name, kind="raw", unique=True,
                               sheets=sheets, sheet=sheet, book=data if sheets else None)
        if second:
            engine.secondary_id, engine.name2 = item["id"], item["name"]
        else:
            engine.source_id, engine.name = item["id"], item["name"]

    def open(self, engine, id, second=False):
        item, frame, book, sheets = self.vault.load(id)
        engine.set_frame(frame, item["name"], second=second, source_id=id,
                         book=book, sheets=sheets, sheet=item["sheet"])

    def edit(self, engine, op, args):
        item = None
        if op == "save_file":
            frame = engine.result_frame(args["previewId"])
            parent = engine.secondary_id if args.get("secondary") else engine.source_id
            item = self.vault.save(frame, args["name"], parent=parent,
                                   note=str(args.get("note", ""))[:100])
        elif op == "rename_file":
            item = self.vault.rename(args["id"], args["name"])
        elif op == "delete_file":
            self.vault.delete(args["id"])
        elif op != "files":
            raise ValueError("未知文件操作")
        # Editing a saved copy never replaces a working frame or clears undo.
        # The client resolves the current label by ID from this fresh listing.
        return dict(item=item, **self.state(engine))
