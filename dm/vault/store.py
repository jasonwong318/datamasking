"""代號 ↔ 實體對照表（vault）。

**呢個檔案係再識別嘅鑰匙，保護級別等同原始文件。**

設計重點
--------
1. **專案級持久化**：``--project 2026Q1審計`` 開一個 SQLite，同一專案跨檔案、
   跨日期都用同一個代號。咁樣先可以將底稿、訪談記錄、盡調報告分批餵俾 AI
   而 AI 仍然串連得到「PERSON_001 喺三份文件入面都係同一個人」。
   如果每次執行重新編號，跨文件分析就冇晒意義。

2. **正規化 key**：``normalize_key()`` 決定咩叫「同一個實體」——
   「陳大文」「陈大文」「陳 大文」都會拎到同一個代號。

3. **代號格式**：``PERSON_001``、``VENDOR_003``——
   每個 (專案, entity_type) 各自有一條遞增序號。
   刻意用固定寬度零填充，避免還原時 ``PERSON_1`` 意外配對到 ``PERSON_11``。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from dm.engine.zh_normalize import normalize_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
    project           TEXT    NOT NULL,
    entity_type       TEXT    NOT NULL,
    norm_key          TEXT    NOT NULL,
    code              TEXT    NOT NULL,
    surface_forms     TEXT    NOT NULL DEFAULT '[]',
    first_seen_file   TEXT,
    first_seen_locator TEXT,
    max_score         REAL    NOT NULL DEFAULT 0.0,
    hit_count         INTEGER NOT NULL DEFAULT 0,
    from_dictionary   INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT    NOT NULL,
    PRIMARY KEY (project, entity_type, norm_key)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_code ON entities (project, code);
CREATE INDEX IF NOT EXISTS idx_type ON entities (project, entity_type);
"""

CODE_WIDTH = 3


@dataclass
class VaultEntry:
    code: str
    entity_type: str
    norm_key: str
    surface_forms: list[str]
    first_seen_file: str | None
    first_seen_locator: str | None
    max_score: float
    hit_count: int
    from_dictionary: bool
    created_at: str

    @property
    def canonical(self) -> str:
        """代表性原始寫法（第一次見到嗰個）。"""
        return self.surface_forms[0] if self.surface_forms else self.norm_key


class Vault:
    """代號分配 + 查詢。同一 ``norm_key`` 永遠拎到同一代號（deterministic）。"""

    def __init__(self, db_path: str | Path | None, project: str = "default") -> None:
        self.project = project
        self.db_path = Path(db_path) if db_path else None
        if self.db_path is not None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self.db_path)
        else:
            # 冇 --project 時用記憶體 DB：單次執行有效，唔會留低任何檔案
            self._conn = sqlite3.connect(":memory:")
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    # ------------------------------------------------------------------
    def code_for(
        self,
        entity_type: str,
        surface_text: str,
        *,
        score: float = 0.0,
        source_file: str | None = None,
        locator: str | None = None,
        from_dictionary: bool = False,
        count: bool = True,
    ) -> str:
        """攞（或分配）一個代號。同一實體重複呼叫必然回傳同一個值。

        ``count=False`` 代表淨係查／分配，唔計入出現次數——
        俾 anonymizer operator 用，避免同一次脫敏被計兩次。
        """
        key = normalize_key(surface_text)
        if not key:
            raise ValueError(f"正規化後為空，無法分配代號：{surface_text!r}")

        row = self._conn.execute(
            "SELECT * FROM entities WHERE project=? AND entity_type=? AND norm_key=?",
            (self.project, entity_type, key),
        ).fetchone()

        if row is not None:
            forms = json.loads(row["surface_forms"])
            if surface_text not in forms:
                forms.append(surface_text)
            self._conn.execute(
                "UPDATE entities SET surface_forms=?, max_score=MAX(max_score, ?), "
                "hit_count=hit_count+?, from_dictionary=MAX(from_dictionary, ?) "
                "WHERE project=? AND entity_type=? AND norm_key=?",
                (
                    json.dumps(forms, ensure_ascii=False),
                    score,
                    int(count),
                    int(from_dictionary),
                    self.project,
                    entity_type,
                    key,
                ),
            )
            self._conn.commit()
            return row["code"]

        code = self._next_code(entity_type)
        self._conn.execute(
            "INSERT INTO entities (project, entity_type, norm_key, code, surface_forms,"
            " first_seen_file, first_seen_locator, max_score, hit_count,"
            " from_dictionary, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                self.project,
                entity_type,
                key,
                code,
                json.dumps([surface_text], ensure_ascii=False),
                source_file,
                locator,
                score,
                int(count),
                int(from_dictionary),
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ),
        )
        self._conn.commit()
        return code

    def _next_code(self, entity_type: str) -> str:
        n = self._conn.execute(
            "SELECT COUNT(*) FROM entities WHERE project=? AND entity_type=?",
            (self.project, entity_type),
        ).fetchone()[0]
        return f"{entity_type}_{n + 1:0{CODE_WIDTH}d}"

    # ------------------------------------------------------------------
    def lookup(self, code: str) -> VaultEntry | None:
        """由代號查返真實實體（還原用）。代號大小寫不敏感。"""
        row = self._conn.execute(
            "SELECT * FROM entities WHERE project=? AND UPPER(code)=UPPER(?)",
            (self.project, code),
        ).fetchone()
        return _row_to_entry(row) if row else None

    def entries(self) -> list[VaultEntry]:
        rows = self._conn.execute(
            "SELECT * FROM entities WHERE project=? ORDER BY entity_type, code",
            (self.project,),
        ).fetchall()
        return [_row_to_entry(r) for r in rows]

    def stats(self) -> dict[str, int]:
        rows = self._conn.execute(
            "SELECT entity_type, COUNT(*) c FROM entities WHERE project=?"
            " GROUP BY entity_type ORDER BY c DESC",
            (self.project,),
        ).fetchall()
        return {r["entity_type"]: r["c"] for r in rows}

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Vault":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _row_to_entry(row: sqlite3.Row) -> VaultEntry:
    return VaultEntry(
        code=row["code"],
        entity_type=row["entity_type"],
        norm_key=row["norm_key"],
        surface_forms=json.loads(row["surface_forms"]),
        first_seen_file=row["first_seen_file"],
        first_seen_locator=row["first_seen_locator"],
        max_score=row["max_score"],
        hit_count=row["hit_count"],
        from_dictionary=bool(row["from_dictionary"]),
        created_at=row["created_at"],
    )
