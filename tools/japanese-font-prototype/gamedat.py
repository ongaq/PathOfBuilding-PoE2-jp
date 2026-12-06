"""PoE2 クライアントの .datc64 から文字列列を読む最小限のリーダー。

列の位置は src/Export/spec.lua の定義に 64bit 版の大きさ (String=8, Key=16, list=16 など) を当てて求めた。
必要な文字列列しか読まないので、表の後ろの列の定義が変わっても影響を受けにくい。
"""
from __future__ import annotations

import struct
from pathlib import Path

# 表ごとの (文字列列名 → 行内オフセット)
STRING_COLUMNS = {
    "baseitemtypes": {"Id": 0, "Name": 32},
    # 日本語版では Text が英語のままで、表示名は Text2 に入っている
    "words": {"Text": 4, "Text2": 48},
    "flavourtext": {"Id": 0, "Text": 10},
    "activeskills": {"Id": 0, "DisplayName": 8, "Description": 16},
    # Id(8) Name(8) GrantedEffect(Key16) の後ろ
    "gemeffects": {"Id": 0, "Name": 8, "Description": 32},
    "gemtags": {"Id": 0, "Name": 8},
    "supportgemfamily": {"Id": 0, "Name": 8},
    "clientstrings": {"Id": 0, "Text": 8},
    "itemclasses": {"Id": 0, "Name": 8},
    # Id(8) Icon(8) Stats(list16) Stat1-4(4x4) PassiveSkillNodeId(2) の後ろ
    "passiveskills": {"Id": 0, "Name": 50},
    "grantedeffectlabels": {"Id": 0, "Label": 8},
    "activeskillweaponrequirement": {"Name": 0},
    # Id(8) HASH16(2) Type(Key16) Level(4) Stat1-4(4xKey16) Domain(4) の後ろ。Name は接辞名 (「蛮人の」など)
    "mods": {"Id": 0, "Name": 98},
    # Id(8) Hash32(4) の後ろ。DisplayText はモッドのタグの表示名。内部用のタグは空
    "tags": {"Id": 0, "DisplayText": 12},
    # カタリスト品質の種類。Description は "Quality (Attack Modifiers)" / "品質 (アタックモッド)" の形
    "alternatequalitytypes": {"Id": 0, "Description": 8},
}
INT_COLUMNS = {
    "words": {"Wordlist": 0},
}
# 他の表の行を指す列 (Key: 行番号 u64 + u64)
KEY_COLUMNS = {
    # Name(8) WeaponClass(list16) の後ろ。ClientStrings の行
    "activeskillweaponrequirement": {"String": 24},
}


class DatFile:
    def __init__(self, path: Path):
        self.raw = path.read_bytes()
        self.name = path.stem.lower()
        self.row_count = struct.unpack_from("<I", self.raw, 0)[0]
        self.data_start = self.raw.find(b"\xbb" * 8)
        if self.data_start < 0:
            raise ValueError(f"{path}: data section not found")
        self.row_size = (self.data_start - 4) // self.row_count if self.row_count else 0

    def _row_base(self, i: int) -> int:
        return 4 + i * self.row_size

    def string(self, i: int, col: str) -> str:
        off = struct.unpack_from("<Q", self.raw, self._row_base(i) + STRING_COLUMNS[self.name][col])[0]
        start = self.data_start + off
        end = start
        raw = self.raw
        while end + 1 < len(raw) and (raw[end] or raw[end + 1]):
            end += 2
        return raw[start:end].decode("utf-16-le", errors="replace")

    def key(self, i: int, col: str) -> int | None:
        """参照先の行番号 (0 始まり)。参照なしは None。"""
        v = struct.unpack_from("<Q", self.raw, self._row_base(i) + KEY_COLUMNS[self.name][col])[0]
        return None if v >= 0xFEFEFEFEFEFEFEFE else v

    def int(self, i: int, col: str) -> int:
        return struct.unpack_from("<i", self.raw, self._row_base(i) + INT_COLUMNS[self.name][col])[0]


def load_pair(game_data: Path, table: str) -> tuple[DatFile, DatFile]:
    """英語版と日本語版を読み、行数が同じことを確かめて返す。"""
    en = DatFile(game_data / "data" / "balance" / f"{table}.datc64")
    ja = DatFile(game_data / "data" / "balance" / "japanese" / f"{table}.datc64")
    if en.row_count != ja.row_count:
        raise ValueError(f"{table}: row count differs (en={en.row_count}, ja={ja.row_count})")
    return en, ja
