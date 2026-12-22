"""PoE2 クライアントの stat description (.csd) から英日の効果文パターンを作る。

トレードサイトの stats.json (import_stats_json.py) に無い効果文（減少形、トレード検索に出ない
ユニーク専用の効果など）を補う。入力は bun_extract_file で取り出した .csd（UTF-16LE）。

.csd の形式（抜粋）:
    description
        1 local_poison_duration_+%_during_flask_effect
        2
            1|# "{0}% increased Duration of Poisons ..."
            #|-1 "{0}% reduced Duration of Poisons ..." negate 1
        lang "Japanese"
        2
            1|# "効果中は...{0}%増加する"
            #|-1 "効果中は...{0}%減少する" negate 1

英語と日本語の行を条件（1|# など）で対応させ、`{n}` を `#` に置き換えたパターンにする。
日本語側は数値の並び順が英語と違うことがあるため、`{k}` のまま残し、k を「英語の文中で
何番目の `#` か (1 始まり)」に付け替えて出力する（Localization.lua が `{k}` を解釈する）。

出力: src/Data/Lang/ja_stats_game.lua
    return {
      { en = "#% reduced Duration of Poisons ...", ja = "効果中は...{1}%減少する" },
      ...
    }
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "src" / "Data" / "Lang" / "ja_stats_game.lua"

LINE_RE = re.compile(r'^\s*(?P<cond>[^"]*?)\s*"(?P<text>(?:[^"\\]|\\.)*)"(?P<rest>.*)$')
PLACEHOLDER_RE = re.compile(r"\{(\d*)(?::[^}]*)?\}")


def strip_markup(text: str) -> str:
    """[A|B] → B, [A] → A（PoB のデータと同じ表示形にする）。"""
    return re.sub(r"\[([^\]|]*)(?:\|([^\]]*))?\]", lambda m: m.group(2) if m.group(2) is not None else m.group(1), text)


def parse_csd(text: str):
    """description ごとに {lang: [(cond, text), ...]} を返す。"""
    blocks = []
    cur = None
    lang = None
    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if stripped == "description" or stripped.startswith("description "):
            cur = {"English": []}
            blocks.append(cur)
            lang = "English"
            continue
        if cur is None:
            continue
        m = re.match(r'^\s*lang "([^"]+)"', line)
        if m:
            lang = m.group(1)
            cur[lang] = []
            continue
        m = LINE_RE.match(line)
        if m and lang is not None:
            cur[lang].append((m.group("cond").strip(), m.group("text")))
    return blocks


def to_pattern(en: str, ja: str):
    """英日の 1 行を (en パターン, ja 書式) にする。対応できなければ None。"""
    en = strip_markup(en).replace("\\n", "\n")
    ja = strip_markup(ja).replace("\\n", "\n")
    if "#" in en or "#" in ja:
        return None
    en_idx = []

    def en_sub(m):
        en_idx.append(m.group(1) or str(len(en_idx)))
        return "#"

    en_pat = PLACEHOLDER_RE.sub(en_sub, en)
    pos = {}
    for i, k in enumerate(en_idx):
        pos.setdefault(k, i + 1)
    ja_keys = []

    def ja_sub(m):
        k = m.group(1) or str(len(ja_keys))
        ja_keys.append(k)
        if k not in pos:
            raise KeyError(k)
        return "{" + str(pos[k]) + "}"

    try:
        ja_fmt = PLACEHOLDER_RE.sub(ja_sub, ja)
    except KeyError:
        return None
    # 英語にあって日本語に無い値は、訳すと情報が欠けるので採らない
    if set(en_idx) != set(ja_keys):
        return None
    return en_pat, ja_fmt


def split_lines(en_pat: str, ja_fmt: str):
    """複数行の効果文は PoB が 1 行ずつ描くので、行ごとに分ける。

    行数が同じで、各行の値の使い方が英日で一致するときだけ分割する。
    """
    en_lines = en_pat.split("\n")
    ja_lines = ja_fmt.split("\n")
    if len(en_lines) == 1:
        return [(en_pat, ja_fmt)]
    split = _split_by_line(en_lines, ja_lines)
    if split:
        return split
    # 日本語は値の位置が別の行に移っていることがある（例: 英語は 1 行目、日本語は 2 行目に値）。
    with_values = [i for i, l in enumerate(en_lines) if "#" in l]
    if len(with_values) > 1:
        return []
    ja_with_values = [i for i, l in enumerate(ja_lines) if re.search(r"\{\d+\}", l)]
    if len(en_lines) == len(ja_lines) and len(with_values) == len(ja_with_values) == 1:
        # 値のある行どうし、残りの行どうしを順に対応させる。行ごとに意味が分かれるので、
        # 1 行目が同じで 2 行目だけ違う効果文（マジック/レアジュエル用など）でも取り違えない
        en_rest = [i for i in range(len(en_lines)) if i != with_values[0]]
        ja_rest = [i for i in range(len(ja_lines)) if i != ja_with_values[0]]
        out = [(en_lines[with_values[0]], ja_lines[ja_with_values[0]].strip())]
        out += [(en_lines[e], ja_lines[j].strip()) for e, j in zip(en_rest, ja_rest)]
        return out
    # 行数が違うときは、値のある英語の行に日本語の全文を 1 行で割り当て、残りの行は空にする
    target = with_values[0] if with_values else 0
    joined = "".join(l.strip() for l in ja_lines)
    return [(l, joined if i == target else "") for i, l in enumerate(en_lines)]


def _split_by_line(en_lines: list[str], ja_lines: list[str]):
    if len(en_lines) != len(ja_lines):
        return []
    out = []
    base = 0
    for el, jl in zip(en_lines, ja_lines):
        n = el.count("#")
        used = [int(k) for k in re.findall(r"\{(\d+)\}", jl)]
        if any(k <= base or k > base + n for k in used) or len(set(used)) != n:
            return []
        jl = re.sub(r"\{(\d+)\}", lambda m: "{" + str(int(m.group(1)) - base) + "}", jl)
        out.append((el, jl))
        base += n
    return out


def read_existing(path: Path) -> dict[str, str]:
    """既存の ja_stats_game.lua の en → ja を読む。"""
    if not path.exists():
        return {}
    lstr = r'"((?:[^"\\]|\\.)*)"'

    def unescape(s: str) -> str:
        return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), s)

    out = {}
    for m in re.finditer(r"\{ en = " + lstr + r", ja = " + lstr + r" \}", path.read_text(encoding="utf-8")):
        out[unescape(m.group(1))] = unescape(m.group(2))
    return out


def lua_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def generate(csd_paths: list[Path], out: Path = OUT, extra: dict[str, str] | None = None) -> dict:
    """.csd 群から ja_stats_game.lua を書き出し、件数を返す。

    extra: .csd に無いが同じ書式で組み立てたパターン (en → ja)。.csd 由来の訳を優先する。
    """
    pairs: dict[str, str] = {}
    stats = {"lines": 0, "pairs": 0, "skipped": 0, "conflict": 0, "extra": 0}
    for path in csd_paths:
        text = path.read_bytes().decode("utf-16-le").lstrip("\ufeff")
        for block in parse_csd(text):
            en_lines = block.get("English", [])
            ja_lines = block.get("Japanese")
            if not ja_lines:
                continue
            ja_by_cond = {}
            for cond, t in ja_lines:
                ja_by_cond.setdefault(cond, t)
            for i, (cond, en) in enumerate(en_lines):
                stats["lines"] += 1
                ja = ja_by_cond.get(cond)
                if ja is None and len(ja_lines) == len(en_lines):
                    ja = ja_lines[i][1]
                if ja is None:
                    stats["skipped"] += 1
                    continue
                r = to_pattern(en, ja)
                if not r:
                    stats["skipped"] += 1
                    continue
                parts = split_lines(*r)
                if "\n" in r[0]:
                    # 複数行のまま訳せるよう全文も入れる (ツールチップは改行で分ける前に全文で照合する)
                    parts = [r] + parts
                if not parts:
                    stats["skipped"] += 1
                    continue
                for e, j in parts:
                    if e.strip() == "" or e == j:
                        continue
                    if e in pairs:
                        if pairs[e] == "" and j:
                            pairs[e] = j  # 複数行の残りとして空にした行より、単独の訳を優先する
                        elif pairs[e] != j:
                            stats["conflict"] += 1
                        continue
                    pairs[e] = j
                    stats["pairs"] += 1

    # 複数行の効果文の箇条書きの行 ("•First Trap: ...", "• 1 Helmet socket") は、パッシブツリーのデータでは
    # 行頭の "•" が無い形で 1 行ずつ入っている。"•" を外した形も入れる (訳の "•" も外す)
    for e, j in list(pairs.items()):
        if e.startswith("•") and j:
            e2 = e.lstrip("•").lstrip()
            j2 = j.lstrip("•").lstrip()
            if e2 and e2 not in pairs:
                pairs[e2] = j2
                stats["bullet"] = stats.get("bullet", 0) + 1

    for e, j in (extra or {}).items():
        if e not in pairs:
            pairs[e] = j
            stats["extra"] += 1

    # 今のクライアントから消えた効果文 (旧リーグのツリー・旧ユニークなど) の訳は、既存の出力から引き継ぐ。
    # PoB は旧版のツリー (TreeData/0_4 など) も読むので、消すとそのツリーのビルドが英語に戻る
    for e, j in read_existing(out).items():
        if e not in pairs and j and e != j and "DNT" not in j.upper():
            pairs[e] = j
            stats["legacy"] = stats.get("legacy", 0) + 1

    # 複数行の効果文は、2 行目以降の行頭や行末に空白が付いていることがある (" Physical damage taken this way ...")。
    # PoB はアイテムの行を前後の空白を除いて描くので、除いた形も入れる
    for e, j in list(pairs.items()):
        e2 = e.strip()
        if j and e2 != e and "\n" not in e and e2 not in pairs:
            pairs[e2] = j.strip()
            stats["trimmed"] = stats.get("trimmed", 0) + 1

    lines = [
        "-- Path of Building",
        "--",
        "-- Data: Lang/ja_stats_game",
        "-- PoE2 クライアントの stat description (.csd) 由来の効果文パターン。",
        "-- tools/japanese-font-prototype/import_game_stat_descriptions.py で生成（手で編集しない）。",
        "-- en の # は数値、ja の {n} は en の n 番目の # に入る値。",
        "--",
        "return {",
    ]
    for e in sorted(pairs):
        lines.append(f'\t{{ en = "{lua_escape(e)}", ja = "{lua_escape(pairs[e])}" }},')
    lines.append("}")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("csd", nargs="+", type=Path, help="bun_extract_file で取り出した .csd ファイル")
    args = ap.parse_args()
    stats = generate(args.csd)
    print(f"lines={stats['lines']} pairs={stats['pairs']} skipped={stats['skipped']} conflict={stats['conflict']} -> {OUT}")


if __name__ == "__main__":
    main()
