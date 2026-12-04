"""日本語化フォークの配布版 (ポータブル版 zip) を作る。

手順:
  1. 追跡中のファイルに未コミットの変更が無いことを確かめる
  2. HEAD を git archive で一時フォルダに書き出す (未追跡ファイルを配布物に混ぜないため)
  3. changelog.txt の先頭にこの版の項目 (VERSION[版][日付] と --note の各行) を足す
     PoB の更新ポップアップは changelog.txt を上から読み、利用者がいま使っている版の項目で止める。
     jp 版の項目が無いと止まる場所が無く、公式の過去の版がすべて並んでしまう
  4. 書き出した中で update_manifest.py を実行し、ファイルのハッシュとバージョンを更新する
  5. 更新した manifest.xml と changelog.txt をリポジトリに戻してコミットする (--no-commit で省略)
  6. manifest.xml の File 一覧に従って、runtime / src などの中身を 1 つのフォルダにまとめて zip にする
     配布版の manifest.xml には Version に branch と platform を付ける (付いていないと開発者モードになり、
     自動更新が止まる)
  7. この版の変更点を dist/release-notes-<版>.md に書き出す (GitHub Releases の説明文に使う)

自動更新は配布版の manifest.xml の Source (このフォークの GitHub リポジトリの {branch}) を見る。
zip を配ったあとは、コミットを配布用ブランチに push すれば、利用者の PoB が次の起動時に更新する。

使い方:
    python tools/release/make_release.py --version 0.23.1-jp.3 --note "変更点1" --note "変更点2"
    python tools/release/make_release.py --version 0.23.1-jp.3 --note "変更点" --no-commit   # 試し作り
changelog.txt に同じ版の項目が既にあるときは --note を省ける (その項目をそのまま使う)。

手順は .claude/skills/release-pob/SKILL.md (/release-pob)。
"""
from __future__ import annotations

import argparse
import datetime
import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as Et
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BRANCH = "release"
PLATFORM = "win32"
PACKAGE_NAME = "PathOfBuilding-PoE2-JP"
# 更新の適用に使う実行ファイルと、それが読み込む DLL。配布物と manifest.xml に必ず入れる
UPDATER_FILES = ("Update.exe", "msvcr100.dll")
# gh は既定でフォーク元を対象にするので、リリースを作るリポジトリを明示する
REPO = "ongaq/PathOfBuilding-PoE2-jp"


def git(*args: str, capture: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=capture)
    return result.stdout.decode("utf-8", errors="replace") if capture else ""


def export_head(dest: Path) -> None:
    data = subprocess.run(["git", "archive", "--format=tar", "HEAD"], cwd=ROOT, check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(dest, filter="data")
        else:  # Python 3.11.4 より前 (中身は自分のリポジトリの git archive なので安全)
            tar.extractall(dest)


def part_paths(manifest: Et.Element) -> dict[str, str]:
    """manifest.cfg と同じく、part ごとのリポジトリ内の場所 (Source の URL の {branch}/ より後ろ)。"""
    paths = {}
    for source in manifest.findall("Source"):
        url = source.get("url", "")
        paths[source.get("part")] = url.split("{branch}/", 1)[1] if "{branch}/" in url else ""
    return paths


def changelog_section(text: str, version: str) -> str | None:
    """changelog.txt から VERSION[version] の項目の本文 (次の VERSION 行の手前まで) を返す。無ければ None。"""
    lines = text.splitlines()
    head = f"VERSION[{version}]["
    for i, line in enumerate(lines):
        if line.startswith(head):
            body = []
            for rest in lines[i + 1:]:
                if rest.startswith("VERSION["):
                    break
                body.append(rest)
            return "\n".join(body).strip("\n")
    return None


def add_changelog_entry(path: Path, version: str, notes: list[str]) -> str:
    """changelog.txt の先頭にこの版の項目を足す (既にあれば足さない)。項目の本文を返す。"""
    text = path.read_bytes().decode("utf-8")
    section = changelog_section(text, version)
    if section is not None:
        if notes:
            raise SystemExit(f"changelog.txt に {version} の項目が既にある。--note を付けずに実行すること")
        return section
    if not notes:
        raise SystemExit(f"changelog.txt に {version} の項目が無い。--note で変更点を渡すこと")
    newline = "\r\n" if "\r\n" in text else "\n"
    body = "\n".join(f"* {n}" for n in notes)
    entry = f"VERSION[{version}][{datetime.date.today():%Y/%m/%d}]\n\n{body}\n\n"
    path.write_bytes((entry.replace("\n", newline) + text).encode("utf-8"))
    return body


def build_zip(export_dir: Path, manifest_path: Path, branch: str, out_zip: Path) -> int:
    tree = Et.parse(manifest_path)
    root = tree.getroot()
    paths = part_paths(root)
    # runtime のファイル (exe・dll・フォント) の更新は Update.exe が適用する。配布物に無いと、利用者の PoB は
    # 「更新を適用」で Update.exe を起動できずに止まる。Update.exe 自身は runtime 以外の part で届ける
    # (runtime のファイルの適用には Update.exe が要るので、runtime に入れると届かない)
    parts = {f.get("name"): f.get("part") for f in root.findall("File")}
    for name in UPDATER_FILES:
        if parts.get(name) in (None, "runtime"):
            raise SystemExit(f"manifest.xml に {name} が無いか、part が runtime になっている (manifest.cfg の [updater] を確認)")
    count = 0
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in root.findall("File"):
            name = f.get("name")
            src = export_dir / paths.get(f.get("part"), "") / name
            if not src.exists():
                raise SystemExit(f"manifest にあるファイルが見つからない: {src}")
            # 実行ファイル名などの {space} は配布時に空白へ戻す (UpdateCheck.lua と同じ扱い)
            zf.write(src, f"{PACKAGE_NAME}/{name.replace('{space}', ' ')}")
            count += 1
        version = root.find("Version")
        version.set("branch", branch)
        version.set("platform", PLATFORM)
        buf = io.BytesIO()
        Et.indent(tree, "\t")
        tree.write(buf, encoding="UTF-8", xml_declaration=True)
        zf.writestr(f"{PACKAGE_NAME}/manifest.xml", buf.getvalue())
    return count


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--version", required=True, help="配布するバージョン (例: 0.23.1-jp.1)")
    ap.add_argument("--note", action="append", default=[],
                    help="この版の変更点 (日本語で 1 行ずつ。何度でも指定できる)。changelog.txt と GitHub Releases に載る")
    ap.add_argument("--branch", default=DEFAULT_BRANCH, help=f"自動更新に使うブランチ (既定: {DEFAULT_BRANCH})")
    ap.add_argument("--out", type=Path, default=ROOT / "dist", help="zip の出力先")
    ap.add_argument("--no-commit", action="store_true", help="manifest.xml をコミットしない (試し作り)")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="未コミットの変更があっても作る (試し作り用。配布物は常に HEAD の内容で作られる)")
    args = ap.parse_args()
    if args.allow_dirty and not args.no_commit:
        raise SystemExit("--allow-dirty は --no-commit と一緒にだけ使える")

    if not args.allow_dirty and git("status", "--porcelain", "--untracked-files=no").strip():
        raise SystemExit("追跡中のファイルに未コミットの変更がある。コミットしてから実行すること")

    with tempfile.TemporaryDirectory() as tmp:
        export_dir = Path(tmp) / "export"
        export_dir.mkdir()
        export_head(export_dir)
        # changelog.txt はハッシュを取る前に足す (manifest.xml に載るハッシュと中身を合わせるため)
        notes = add_changelog_entry(export_dir / "changelog.txt", args.version, args.note)
        subprocess.run([sys.executable, "update_manifest.py", "--quiet", "--in-place", "--set-version", args.version],
                       cwd=export_dir, check=True)
        new_manifest = export_dir / "manifest.xml"

        if not args.no_commit:
            shutil.copyfile(new_manifest, ROOT / "manifest.xml")
            shutil.copyfile(export_dir / "changelog.txt", ROOT / "changelog.txt")
            git("add", "manifest.xml", "changelog.txt")
            git("commit", "-q", "-m", f"配布版 {args.version} の manifest.xml と変更履歴を更新")

        args.out.mkdir(parents=True, exist_ok=True)
        out_zip = args.out / f"{PACKAGE_NAME}-{args.version}.zip"
        count = build_zip(export_dir, new_manifest, args.branch, out_zip)
        notes_file = args.out / f"release-notes-{args.version}.md"
        notes_file.write_text(notes + "\n", encoding="utf-8")

    print(f"{out_zip} ({count} ファイル, {out_zip.stat().st_size // (1024 * 1024)} MB)")
    print(f"変更点: {notes_file}")
    if args.no_commit:
        print("試し作りのため manifest.xml と changelog.txt はコミットしていない")
    else:
        print("次の手順:")
        print(f"  git push origin HEAD:{args.branch}")
        print(f"  git tag v{args.version}")
        print(f"  git push origin v{args.version}")
        print(f"  gh release create v{args.version} \"{out_zip}\" --repo {REPO} --verify-tag --title v{args.version}"
              f" --notes-file \"{notes_file}\"")


if __name__ == "__main__":
    main()
