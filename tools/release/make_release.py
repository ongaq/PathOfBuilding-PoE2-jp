"""日本語化フォークの配布版 (ポータブル版 zip) を作る。

手順:
  1. 追跡中のファイルに未コミットの変更が無いことを確かめる
  2. HEAD を git archive で一時フォルダに書き出す (未追跡ファイルを配布物に混ぜないため)
  3. 書き出した中で update_manifest.py を実行し、ファイルのハッシュとバージョンを更新する
  4. 更新した manifest.xml をリポジトリに戻してコミットする (--no-commit で省略)
  5. manifest.xml の File 一覧に従って、runtime / src などの中身を 1 つのフォルダにまとめて zip にする
     配布版の manifest.xml には Version に branch と platform を付ける (付いていないと開発者モードになり、
     自動更新が止まる)

自動更新は配布版の manifest.xml の Source (このフォークの GitHub リポジトリの {branch}) を見る。
zip を配ったあとは、コミットを配布用ブランチに push すれば、利用者の PoB が次の起動時に更新する。

使い方:
    python tools/release/make_release.py --version 0.23.1-jp.1
    python tools/release/make_release.py --version 0.23.1-jp.1 --no-commit   # 試し作り

手順は .claude/skills/release-pob/SKILL.md (/release-pob)。
"""
from __future__ import annotations

import argparse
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


def build_zip(export_dir: Path, manifest_path: Path, branch: str, out_zip: Path) -> int:
    tree = Et.parse(manifest_path)
    root = tree.getroot()
    paths = part_paths(root)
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
        subprocess.run([sys.executable, "update_manifest.py", "--quiet", "--in-place", "--set-version", args.version],
                       cwd=export_dir, check=True)
        new_manifest = export_dir / "manifest.xml"

        if not args.no_commit:
            shutil.copyfile(new_manifest, ROOT / "manifest.xml")
            git("add", "manifest.xml")
            git("commit", "-q", "-m", f"配布版 {args.version} の manifest.xml を更新")

        args.out.mkdir(parents=True, exist_ok=True)
        out_zip = args.out / f"{PACKAGE_NAME}-{args.version}.zip"
        count = build_zip(export_dir, new_manifest, args.branch, out_zip)

    print(f"{out_zip} ({count} ファイル, {out_zip.stat().st_size // (1024 * 1024)} MB)")
    if args.no_commit:
        print("試し作りのため manifest.xml はコミットしていない")
    else:
        print("次の手順:")
        print(f"  git push origin HEAD:{args.branch}")
        print(f"  gh release create v{args.version} \"{out_zip}\" --target {args.branch} --title v{args.version}")


if __name__ == "__main__":
    main()
