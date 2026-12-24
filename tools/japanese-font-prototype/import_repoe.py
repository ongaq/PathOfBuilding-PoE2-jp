"""公開データ (repoe-fork) から、手元のクライアントのデータに無い日本語を足す。

https://repoe-fork.github.io/poe2/ は PoE2 クライアントから取り出した JSON で、英語版と日本語版がある。
ゲーム本体が無い環境で上流の新しい版を取り込んだときに使う。すでにある訳は変えず、無いものだけを足す
(ベースタイプだけは、改名に追従するため PoB が持つものを公式の今の名前にそろえる)。

  - src/Data/Lang/ja_keywords.lua   : キーワードの説明 (全体を作り直す)
  - src/Data/Lang/ja_stats_game.lua : 効果文
  - src/Data/Lang/ja_game.lua       : パッシブ名・スキル名・説明文
  - src/Data/TradeItemNamesJa.lua   : ベースタイプ・接辞名 (接辞名は手元のクライアントのデータから)

使い方:
    python tools/japanese-font-prototype/import_repoe.py --download   # 約 75MB を gamedata/repoe/ に置いてから足す
    python tools/japanese-font-prototype/import_repoe.py              # 置いてあるものを使う
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import import_game_data as gamedata
import import_game_stat_descriptions as statdesc
from import_game_data import ROOT, lua_str, translated

BASE_URL = "https://repoe-fork.github.io/poe2/"
CACHE = Path(__file__).resolve().parent / "gamedata" / "repoe"
KEYWORDS_OUT = ROOT / "src" / "Data" / "Lang" / "ja_keywords.lua"
TREE = ROOT / "src" / "TreeData" / "1_0" / "tree.lua"

SPECIFIC = "stat_translations/specific_skill_stat_descriptions/"
# import_game_data.py の CSD_FILES と同じ範囲・同じ順
STAT_FILES = [f"stat_translations/{n}.min.json" for n in (
    "stat_descriptions", "advanced_mod_stat_descriptions", "gem_stat_descriptions", "skill_stat_descriptions",
    "meta_gem_stat_descriptions", "active_skill_gem_stat_descriptions", "passive_skill_stat_descriptions")]
DATA_FILES = [f"{n}.min.json" for n in ("keywords", "base_items", "skill_gems", "skills", "world_areas")]
DATA_FILES.append("passive_skill_trees/Default.min.json")

NUMBER = re.compile(r"[+-]?[\d#][\d.,]*")
MARKUP = re.compile(r"\[([^|\]]+)(?:\|([^\]]*))?\]")
JAPANESE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
LUA_STRING = r'"((?:[^"\\]|\\.)*)"'


def fetch(path: str) -> bytes:
    req = urllib.request.Request(BASE_URL + urllib.parse.quote(path), headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def download() -> None:
    files = DATA_FILES + STAT_FILES
    index = fetch(SPECIFIC).decode("utf-8")
    files += [SPECIFIC + urllib.parse.unquote(h).split("/")[-1] for h in re.findall(r'href="([^"]*\.min\.json)"', index)]

    def one(path: str) -> int:
        body = fetch(path)
        out = CACHE / path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(body)
        return len(body)

    with ThreadPoolExecutor(8) as ex:
        size = sum(ex.map(one, files + ["Japanese/" + f for f in files]))
    (CACHE / "version.txt").write_bytes(fetch("version.txt"))
    print(f"取得: {len(files) * 2} ファイル {size / 1e6:.0f}MB")


def load(path: str):
    """英語版と日本語版の組。"""
    return tuple(json.loads((CACHE / d / path).read_text(encoding="utf-8")) for d in ("", "Japanese"))


def stat_lines():
    """効果文の (英語, 日本語) を、マークアップ付きのまま順に返す。"""
    specific = sorted(p.name for p in (CACHE / SPECIFIC).glob("*.min.json"))
    for path in STAT_FILES + [SPECIFIC + n for n in specific]:
        en, ja = load(path)
        by_ids = {tuple(x["ids"]): x.get("Japanese") for x in ja}
        for x in en:
            en_lines, ja_lines = x.get("English") or [], by_ids.get(tuple(x["ids"])) or []
            for i, line in enumerate(en_lines):
                hit = next((j for j in ja_lines if j["condition"] == line["condition"]), None)
                if hit is None and len(en_lines) == len(ja_lines):
                    hit = ja_lines[i]
                if hit:
                    yield line["string"], hit["string"]


def merge_section(path: Path, section: str | None, add: dict[str, str], fmt, override: bool = False) -> list[str]:
    """並べ替え済みの表に行を足す。section は「\\t名前 = {」の見出し (None なら return の直下)。"""
    lines = path.read_text(encoding="utf-8").splitlines()
    start = lines.index("return {" if section is None else f"\t{section} = {{") + 1
    end = lines.index("}" if section is None else "\t},", start)
    key_re = re.compile(r"^\t\{ en = " + LUA_STRING if section is None else r"^\t\t\[" + LUA_STRING)

    def unescape(s: str) -> str:
        return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), s)

    rows = {unescape(key_re.match(l).group(1)): l for l in lines[start:end]}
    changed = [k for k, v in add.items() if (k not in rows or override) and rows.get(k) != fmt(k, v)]
    for k in changed:
        rows[k] = fmt(k, add[k])
    lines[start:end] = [rows[k] for k in sorted(rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return changed


def joined_lines() -> set[str]:
    """PoB が 1 行で持つ効果文 (数値は #)。"""
    out = set()
    for name in ("QueryMods", "TradeSiteStats", "ModCache"):
        text = (ROOT / "src" / "Data" / f"{name}.lua").read_text(encoding="utf-8")
        for s in re.findall(LUA_STRING, text):
            if " " in s:
                out.add(NUMBER.sub("#", re.sub(r"\\(.)", r"\1", s)))
    return out


def add_stats() -> list[str]:
    pairs: dict[str, str] = {}
    for en, ja in stat_lines():
        r = statdesc.to_pattern(en, ja)
        if not r:
            continue
        parts = statdesc.split_lines(*r)
        if "\n" in r[0]:
            parts = [r] + parts
        for e, j in parts:
            if e.strip() and e != j and "DNT" not in (e + j).upper() and not pairs.get(e):
                pairs[e] = j
    # トレード検索・ModCache は、複数行の効果文を空白でつないだ 1 行で持つ
    joined = joined_lines()
    for e, j in list(pairs.items()):
        if "\n" in e and j and NUMBER.sub("#", " ".join(e.split("\n"))) in joined:
            text = j.split("\n")[0].strip()
            # 英語の行が大文字か字下げで始まるなら別の文なので空白を挟み、続きの行ならそのままつなぐ
            if len(j.split("\n")) == len(e.split("\n")):
                for el, jl in list(zip(e.split("\n"), j.split("\n")))[1:]:
                    head = el.lstrip()[:1]
                    separate = head.isupper() or (el[:1] == " " and not head.islower())
                    text += (" " if separate else "") + jl.strip()
            else:
                text = "".join(l.strip() for l in j.split("\n"))
            pairs.setdefault(" ".join(e.split("\n")), text)
    # ツリーのデータは、箇条書きの行頭の "•" を外した形で持つ (import_game_stat_descriptions.py と同じ)
    for e, j in list(pairs.items()):
        if e.startswith("•") and j:
            pairs.setdefault(e.lstrip("•").lstrip(), j.lstrip("•").lstrip())
    # 公式の日本語版でもまだ英語のままの文は入れない
    pairs = {e: j for e, j in pairs.items() if not j or JAPANESE.search(j) or not re.search(r"[A-Za-z]{3}", j)}
    return merge_section(statdesc.OUT, None, pairs, lambda k, v: f"\t{{ en = {lua_str(k)}, ja = {lua_str(v)} }},")


def add_game() -> dict[str, list[str]]:
    passives: dict[str, str] = {}
    skills: dict[str, str] = {}
    strings: dict[str, str] = {}

    def put(table: dict, e: str | None, j: str | None) -> None:
        e, j = (statdesc.strip_markup(s or "").replace("\r", "") for s in (e, repair_markup(j or "", {})))
        # {0} や <<…>> は実行時に置き換わる仮の名前。英語側が DNT のものは作りかけ
        if translated(e, j) and "DNT" not in e and not re.search(r"\{\d|<<", e):
            table.setdefault(e, j)

    en, ja = load("passive_skill_trees/Default.min.json")
    for k, v in en["passives"].items():
        put(passives, v["name"], ja["passives"].get(k, {}).get("name"))
    en, ja = load("skills.min.json")
    for k, v in en.items():
        a, b = v.get("active_skill"), ja.get(k, {}).get("active_skill")
        if a and b:
            put(skills, a["display_name"], b["display_name"])
            put(strings, a["description"], b["description"])
    en, ja = load("skill_gems.min.json")
    for k, v in en.items():
        put(strings, v.get("support_text"), ja.get(k, {}).get("support_text"))

    def fmt(k: str, v: str) -> str:
        return f"\t\t[{lua_str(k)}] = {lua_str(v)},"

    return {name: merge_section(gamedata.GAME_OUT, name, table, fmt)
            for name, table in (("passives", passives), ("skills", skills), ("strings", strings))}


def add_types() -> list[str]:
    en, ja = load("base_items.min.json")
    bases = set()
    for f in (ROOT / "src" / "Data" / "Bases").glob("*.lua"):
        bases.update(re.findall(r'^\s*name = "([^"]+)"', f.read_text(encoding="utf-8"), re.M))
    types: dict[str, str] = {}
    for k, v in en.items():
        j = ja.get(k, {}).get("name")
        if translated(v["name"], j):
            types.setdefault(v["name"], j)

    def fmt(k: str, v: str) -> str:
        return f"\t\t[{lua_str(k)}] = {lua_str(v)},"

    out = merge_section(gamedata.NAMES_OUT, "type", types, fmt)
    return out + merge_section(gamedata.NAMES_OUT, "type", {k: v for k, v in types.items() if k in bases}, fmt, override=True)


def add_affixes() -> list[str]:
    """接辞名。上流で増えたモッドの分を、手元のクライアントのデータ (Mods) から足す。"""
    if not (gamedata.DEFAULT_CACHE / "data" / "balance" / "mods.datc64").exists():
        return []
    names, by_mod = gamedata.gen_affixes(gamedata.DEFAULT_CACHE)
    # 硬貨の接辞 ("- Strike True") はアセンダンシーのパッシブかスキルの名前なので、手元のデータに無いものはその訳から作る。
    # "- I am the Thunder" と "I am the Thunder..." のように、記号や大文字・小文字が違うものがある
    def bare(name: str) -> str:
        return re.sub(r"^and|[^a-z]", "", name.lower().lstrip("."))

    game = gamedata.read_existing_game()
    known = {bare(en): ja.strip(".") for table in ("skills", "passives") for en, ja in game.get(table, {}).items()}
    for affix in set(gamedata.pob_affixes().values()):
        if affix.startswith("- ") and affix not in names and bare(affix[2:]) in known:
            names[affix] = "- " + known[bare(affix[2:])]

    def fmt(k: str, v: str) -> str:
        return f"\t\t[{lua_str(k)}] = {lua_str(v)},"

    return merge_section(gamedata.NAMES_OUT, "affix", names, fmt) + merge_section(gamedata.NAMES_OUT, "affixByMod", by_mod, fmt)


def line_key(text: str) -> str:
    """効果文の行を、数値を # にした形にする (Localization.lua の KeywordsForLine と同じ規則)。"""
    text = re.sub(r"\{\d*(?::[^}]*)?\}", "#", statdesc.strip_markup(text))
    return NUMBER.sub("#", text).strip()


def repair_markup(text: str, names: dict[str, str]) -> str:
    """公式の日本語にある印の付け間違いを直す。

    かっこの片方が無いもの ([Id|語 / Id|語])、閉じかっこの余り、語が英語のまま ([Hit|Hit]) がある。
    """
    text = re.sub(r"(\[[A-Za-z-]+\|[^\[\]|]+)(?=\[)", r"\1]", text)
    text = re.sub(r"(?<![\[A-Za-z-])([A-Z][A-Za-z-]*\|[^\[\]|]+\])", r"[\1", text)
    parts, pos = [], 0
    for m in MARKUP.finditer(text):
        shown = m.group(2) or m.group(1)
        if shown.isascii() and m.group(1) in names:
            shown = names[m.group(1)]
        parts += [text[pos:m.start()].replace("]", ""), f"[{m.group(1)}|{shown}]"]
        pos = m.end()
    return "".join(parts) + text[pos:].replace("]", "")


# 公式が後から変えた語 (古い語, 今の語)。取り込み済みの訳は上書きしないので、語だけをそろえる
RENAMED = (("埋もれし刃", "埋もれた刃"),)


def rename_terms() -> int:
    text = statdesc.OUT.read_text(encoding="utf-8")
    count = 0
    for old, new in RENAMED:
        count += text.count(old)
        text = text.replace(old, new)
    statdesc.OUT.write_text(text, encoding="utf-8")
    return count


def gen_keywords() -> tuple[int, int, list[str]]:
    en, ja = load("keywords.min.json")
    popups = {}
    # 語が英語のままの印は、他の説明文でいちばん多く使われている語にする
    shown: dict[str, Counter] = {}
    for v in ja.values():
        for m in MARKUP.finditer(v["definition"] or ""):
            if m.group(2) and not m.group(2).isascii():
                shown.setdefault(m.group(1), Counter())[m.group(2)] += 1
    names = {k: c.most_common(1)[0][0] for k, c in shown.items()}
    for k, v in en.items():
        j = ja.get(k, {})
        if v["definition"] and translated(v["definition"], j.get("definition", "")):
            popups[k] = (j["term"] or v["term"], repair_markup(j["definition"].replace("\r", ""), names))

    # ツリーの効果文のうち、キーワードの付いているもの。訳文のどの語が何のキーワードかを行ごとに持つ
    # (語だけで探すと、「スタン閾値」の「スタン」のような別の語の一部にまで当たる)
    tree = TREE.read_text(encoding="utf-8")
    wanted = {}
    for stats in re.findall(r"\bstats=\{(.*?)\n\t*\}", tree, re.S):
        for s in re.findall(LUA_STRING, stats):
            for line in s.replace("\\n", "\n").replace('\\"', '"').split("\n"):
                wanted.setdefault(line_key(line), line)
    marks: dict[str, dict[str, str]] = {}
    for e, j in stat_lines():
        for line in e.split("\n"):
            # ツリーのデータは箇条書きの行頭の "•" を外した形で持つ
            key = line_key(line.strip().lstrip("•"))
            if key not in wanted or "[" not in e:
                continue
            # 複数行の文は語順の都合で行が入れ替わって表示されるので、訳文全体の印を使う
            words = {m.group(2) or m.group(1): m.group(1) for m in MARKUP.finditer(j)}
            # 同じ行が別の効果文にも出てくるので、印は集める (訳文に無い語は下線が付かないだけ)
            for w, k in words.items():
                if k in popups:
                    marks.setdefault(key, {}).setdefault(w, k)
                else:
                    marks.setdefault(key, {})
    lines = [
        "-- Path of Building",
        "--",
        "-- Data: Lang/ja_keywords",
        "-- キーワード (パッシブツリーの説明で下線の付く語) の日本語。",
        "-- tools/japanese-font-prototype/import_repoe.py が公開データ (repoe-fork) から生成。手で編集しないこと。",
        "--   popups[キーワードの Id] = { name = 見出し, description = 説明 ([Id|表示する語] の印を含む) }",
        "--   lines[英語の効果文 (数値は #)] = { [訳文の中の語] = キーワードの Id }",
        "--",
        "return {",
        "\tpopups = {",
    ]
    lines += [f"\t\t[{lua_str(k)}] = {{ name = {lua_str(n)}, description = {lua_str(d)} }}," for k, (n, d) in sorted(popups.items())]
    lines += ["\t},", "\tlines = {"]
    for key in sorted(marks):
        body = ", ".join(f"[{lua_str(w)}] = {lua_str(k)}" for w, k in sorted(marks[key].items()))
        lines.append(f"\t\t[{lua_str(key)}] = {{ {body} }}," if body else f"\t\t[{lua_str(key)}] = {{ }},")
    lines += ["\t},", "}"]
    KEYWORDS_OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(popups), len(marks), sorted(v for k, v in wanted.items() if k not in marks)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--download", action="store_true", help="公開データを取り直す")
    ap.add_argument("--verbose", action="store_true", help="足したものを全て表示する")
    args = ap.parse_args()
    if args.download:
        download()
    print("公開データの版:", (CACHE / "version.txt").read_text().strip())
    results = {"stats": add_stats(), **add_game(), "types": add_types(), "affixes": add_affixes()}
    for name, added in results.items():
        print(f"{name}: {len(added)} 件")
        if args.verbose:
            print("\n".join("    " + a.replace("\n", "\\n") for a in added))
    print(f"今の公式の語にそろえた箇所: {rename_terms()}")
    popups, marks, rest = gen_keywords()
    print(f"keywords: {popups} 件、効果文の印 {marks} 行 (公開データに無い行 {len(rest)})")
    if args.verbose:
        print("\n".join("    " + r for r in rest))


if __name__ == "__main__":
    main()
