"""
日本語ビットマップフォント生成プロトタイプ

PoB の SimpleGraphic ランタイムが使用する .tgf + .tga フォーマット仕様で
日本語グリフを含むフォントを生成する。

ファイル仕様（既存フォントから逆解析）:
  .tgf: テキスト形式、複数 HEIGHT セクション (HEIGHT 10/12/14/16/18/20/22/24/26/28/32/36/40/48/56/64)
        各セクション内に `GLYPH x y w sl sr; // index (char)` 行
  .tga: 32bpp RGBA、image_type 10 (RLE) または 2 (uncompressed)、白色グリフ
        本スクリプトは容量削減のため RLE (行単位のパケット) で出力する
  --all-fonts では .tga は --name のフォントの分だけを作り、他のフォントの .tgf 先頭に
  "TEXTURE <name>;" を書いて共有させる（フォーク版 SimpleGraphic.dll が必要）

注意:
  現状の SimpleGraphic.dll は glyphs[128] の固定配列で 7-bit ASCII 範囲のみ対応。
  本スクリプトが生成する Unicode コードポイントを使う .tgf は、
  レンダラ側 (engine/render/r_font.cpp) を改修した SimpleGraphic.dll でのみ使用可能。
  詳細は FINDINGS.md を参照。
"""
from __future__ import annotations

from itertools import groupby
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

# SimpleGraphic の既存フォントが備えるサイズ群
FONT_SIZES = [10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 32, 36, 40, 48, 56, 64]

# 必ず含めるベース文字セット (ASCII + ひらがな + カタカナ + 主要記号)
BASE_CHARSET = (
    "".join(chr(i) for i in range(32, 127))     # ASCII印字可能
    + "".join(chr(i) for i in range(0x3041, 0x3097))  # ひらがな
    + "".join(chr(i) for i in range(0x30A1, 0x30FB))  # カタカナ
    + "、。「」『』・ー※→←↑↓〜"                       # 主要記号
)


def load_joyo_kanji(path: Path) -> set[str]:
    """常用漢字表 (joyo_kanji.txt、'#' 行はコメント) を読み込む。

    IME で入力された任意の漢字を検索欄などで表示できるようにするため、
    翻訳・アイテム名に出てこない漢字もフォントに含める。
    """
    chars: set[str] = set()
    if not path.exists():
        return chars
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        chars |= {ch for ch in line.strip() if ord(ch) > 0x7F}
    chars.add("叱")  # 「𠮟」の代わりに一般に使われる字体
    chars.add("翡")  # 以前の訳 (翡翠) で使っていた字。訳が「ヒスイ」に変わっても、入力した文で表示できるように残す
    return chars


def collect_input_chars() -> set[str]:
    """IME で打てる記号類 (全角英数・全角記号・半角カナ・丸数字など) と、JIS 第一水準の漢字を集める。

    翻訳に出てこない字は、検索欄やメモに打つと「[U+FF20]」のように表示されてしまう。
    常用漢字は load_joyo_kanji で足している。ここでは漢字以外と、常用外でもよく使う
    第一水準の漢字 (「之」「也」「伊」など) を足す。第二水準 (約 3,400 字) は字数がほぼ倍になるので入れない。
    """
    chars: set[str] = set()
    for first, last in (
        (0x3000, 0x303F),  # CJK の記号と句読点
        (0xFF01, 0xFF5E),  # 全角英数・全角記号
        (0xFF61, 0xFF9F),  # 半角カナ
        (0xFFE0, 0xFFE6),  # 全角の通貨記号など
    ):
        chars |= {chr(cp) for cp in range(first, last + 1)}
    # Windows の IME が出す符号 (cp932) の非漢字の区: 記号、英数、かな、ギリシャ、キリル、罫線、丸数字など。
    # shift_jis / euc_jp だと「～」「－」が別の符号 (U+301C / U+2212) になるので cp932 で引く
    for lead in (0x81, 0x82, 0x83, 0x84, 0x87):
        for trail in range(0x40, 0xFD):
            try:
                ch = bytes([lead, trail]).decode("cp932")
            except UnicodeDecodeError:
                continue
            if len(ch) == 1 and ord(ch) > 0x7F:
                chars.add(ch)
    # JIS 第一水準の漢字: cp932 の 0x889F - 0x9872
    for lead in range(0x88, 0x99):
        for trail in range(0x40, 0xFD):
            if not (0x889F <= (lead << 8 | trail) <= 0x9872):
                continue
            try:
                ch = bytes([lead, trail]).decode("cp932")
            except UnicodeDecodeError:
                continue
            if len(ch) == 1:
                chars.add(ch)
    # 声点 (U+302A-302F) と縦書き用の繰り返し記号 (U+3031-3035) は、横書きの欄では打たず、
    # セルの外に描かれて絵が切れる (サイズによっては何も残らない) ので除く
    chars -= {chr(cp) for cp in range(0x302A, 0x3030)}
    chars -= {chr(cp) for cp in range(0x3031, 0x3036)}
    return chars


def split_missing_glyphs(chars: set[str], font: ImageFont.FreeTypeFont) -> tuple[set[str], set[str]]:
    """TTF に字形がある字と無い字に分ける。

    無い字を描くと代替の字形 (豆腐) が焼き込まれるので、収録から外す。
    存在しない符号 U+FFFF と同じ絵になる字を「無い」とみなす (空白は絵が無いので残す)。
    """
    def picture(ch: str) -> tuple:
        mask = font.getmask(ch)
        return (mask.size, bytes(mask), font.getlength(ch))

    notdef = picture("￿")
    present: set[str] = set()
    missing: set[str] = set()
    for ch in chars:
        if ch.isspace() or picture(ch) != notdef:
            present.add(ch)
        else:
            missing.add(ch)
    return present, missing


def collect_chars_from_lang_files(lang_dir: Path) -> set[str]:
    """src/Data/Lang/*.lua から使われている全 CJK 文字を抽出する。

    翻訳テーブルの値（日本語）に登場する全ての非 ASCII 文字を集めることで、
    既存翻訳に必要なグリフを過不足なくフォントに含める。
    """
    chars: set[str] = set()
    if not lang_dir.exists():
        return chars
    for lua_file in lang_dir.glob("*.lua"):
        chars |= collect_chars_from_file(lua_file)
    return chars


def collect_chars_from_src(src_dir: Path) -> set[str]:
    """src/ 以下の全 .lua から非 ASCII 文字を抽出する。

    翻訳テーブル (Data/Lang) 以外にも、アイテム名対応表 (Data/TradeItemNamesJa.lua) や
    Localization.lua 内の文字列リテラルなど画面に出る日本語があるため、src 全体を走査する。
    コメント由来の文字も入るが、グリフが増えるだけで害はない。
    """
    chars: set[str] = set()
    if not src_dir.exists():
        return chars
    for lua_file in src_dir.rglob("*.lua"):
        chars |= collect_chars_from_file(lua_file)
    return chars


def collect_chars_from_file(lua_file: Path) -> set[str]:
    """1 ファイルから非 ASCII 文字 (BOM 除く) を抽出する。"""
    text = lua_file.read_text(encoding="utf-8")
    return {ch for ch in text if ord(ch) > 0x7F and ord(ch) != 0xFEFF}


def measure_glyph(font: ImageFont.FreeTypeFont, ch: str) -> tuple[int, int, int, int]:
    """グリフの (描画幅, 左余白, 右余白, advance) を取得。"""
    bbox = font.getbbox(ch)
    left, top, right, bottom = bbox
    width = max(right - left, 1)
    advance = int(font.getlength(ch))
    sl = max(left, 0)
    sr = max(advance - right, 0)
    return width, sl, sr, advance


def pick_y_offset(chars: str, font: ImageFont.FreeTypeFont) -> int:
    """全グリフで最も高いインクの上端がセルの 1 行目に来るオフセットを返す。

    Noto Sans JP はアセンダが大きく、原点のまま描くとインクが下寄りになり、
    漢字の下端や g/j/p/q/y の下側がセル (高さ = HEIGHT) からはみ出して切れる。
    上端を詰めることで、はみ出し (= 切れる量) を最小にする。
    """
    return -min(font.getbbox(ch)[1] for ch in chars)


def pack_glyphs(
    chars: str, font: ImageFont.FreeTypeFont, pixel_height: int, atlas_size: int,
    y_offset: int = 0, lowerable: set[str] | None = None
) -> tuple[Image.Image, list[dict]]:
    """グリフをアトラスにシェルフ詰めで配置。

    y_offset: セル上端から描画原点までのオフセット (pick_y_offset で決める)
    lowerable: y_offset を決めるときに含めなかった字。インクがセルの上にはみ出すときは、
               はみ出した分だけ下げて描く (下端がセルに収まる範囲で)

    各グリフは「幅 w × 高さ pixel_height」のセル画像に描いてからアトラスへ貼る。
    セルからはみ出したインクは切り捨てられ、隣のセル（特に下の段）に入り込まない。
    以前はアトラスに直接描いていたため、下に伸びた字形が下の段の文字の上端に入り込み、
    画面上で「文字の上に別の文字の欠片が見える」原因になっていた。
    """
    row_height = pixel_height + 2  # 既存フォント観察値: 行間 +2px
    atlas = Image.new("RGBA", (atlas_size, atlas_size), (255, 255, 255, 0))

    placements: list[dict] = []
    # 端から 1px 空ける（テクスチャはリピート指定なので、線形補間で反対側の端を拾わないように）
    cur_x = 1
    cur_y = 1
    for ch in chars:
        w, sl, sr, _adv = measure_glyph(font, ch)
        if cur_x + w + 1 > atlas_size:
            cur_x = 1
            cur_y += row_height
            if cur_y + pixel_height + 1 > atlas_size:
                # あふれた。呼び出し側がアトラスを大きくして詰め直す
                break

        # 白色不透明でグリフを描画 (PoB は SetDrawColor で着色する想定)
        # インクの左端をセル左端に合わせる (getbbox の left は 0 以下)
        left, top, _right, bottom = font.getbbox(ch)
        y = y_offset
        if lowerable and ch in lowerable and top + y < 0:
            y += min(-(top + y), max(pixel_height - (bottom + y), 0))
        cell = Image.new("RGBA", (w, pixel_height), (255, 255, 255, 0))
        ImageDraw.Draw(cell).text((-left, y), ch, font=font, fill=(255, 255, 255, 255))
        atlas.paste(cell, (cur_x, cur_y))
        placements.append(
            {
                "codepoint": ord(ch),
                "char": ch,
                "x": cur_x,
                "y": cur_y,
                "w": w,
                "sl": sl,
                "sr": sr,
            }
        )
        cur_x += w + 1
    return atlas, placements


def write_tga_uncompressed(image: Image.Image, path: Path) -> None:
    """Type 2 (非圧縮) 32bpp RGBA TGA を書き出す。"""
    # Pillow の TGA セーバは type 10 (RLE) を出すが、より単純な type 2 で出力する
    # → stb_image / 一般的 TGA リーダの両方で読める
    width, height = image.size
    pixels = image.tobytes("raw", "BGRA")  # TGA は BGRA バイト順
    header = bytes(
        [
            0,  # ID length
            0,  # ColorMap type
            2,  # ImageType: uncompressed truecolor
            0, 0, 0, 0, 0,  # ColorMap spec (unused)
            0, 0,  # X origin
            0, 0,  # Y origin
            width & 0xFF, (width >> 8) & 0xFF,
            height & 0xFF, (height >> 8) & 0xFF,
            32,  # Pixel depth
            0x28,  # Image descriptor: bits 0-3 alpha=8, bit5 top-left origin
        ]
    )
    path.write_bytes(header + pixels)


def write_tga_rle(image: Image.Image, path: Path) -> None:
    """Type 10 (RLE) 32bpp RGBA TGA を書き出す。

    アトラスの大半は透明画素なので非圧縮より大幅に小さくなる。
    SimpleGraphic の TGA ローダ (engine/core/core_image.cpp) は 1 パケットが
    行をまたぐと "overlong row" で読み込みを失敗させるため、パケットは行ごとに区切る。
    """
    try:
        import numpy as np
    except ImportError:
        np = None  # numpy が無ければ標準ライブラリで同じ結果を出す (少し遅い)

    width, height = image.size
    raw = image.tobytes("raw", "BGRA")
    if np is not None:
        # BGRA の 4 バイトを 1 つの uint32 として扱い、同色の連続 (run) を検出する
        bgra = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 4)
        px = bgra.view("<u4").reshape(height, width)
    out = bytearray(
        [
            0, 0, 10,  # ID length / ColorMap type / ImageType: RLE truecolor
            0, 0, 0, 0, 0,
            0, 0, 0, 0,
            width & 0xFF, (width >> 8) & 0xFF,
            height & 0xFF, (height >> 8) & 0xFF,
            32,
            0x28,  # alpha=8bit, top-left origin
        ]
    )
    for y in range(height):
        # 値が変わる位置で run に分割
        if np is not None:
            row = px[y]
            row_bytes = bgra[y].tobytes()
            starts = np.flatnonzero(np.concatenate(([True], row[1:] != row[:-1])))
            lengths = np.diff(np.append(starts, width))
            runs = zip(starts.tolist(), lengths.tolist())
        else:
            row_bytes = raw[y * width * 4:(y + 1) * width * 4]
            runs = _row_runs(row_bytes, width)
        raw_start = -1  # 書き出し待ちの「長さ 1 の run」の開始位置
        for s, n in runs:
            if n == 1:
                if raw_start < 0:
                    raw_start = s
                continue
            if raw_start >= 0:
                _emit_raw(out, row_bytes, raw_start, s)
                raw_start = -1
            pixel = row_bytes[s * 4:s * 4 + 4]
            while n > 0:
                k = min(n, 128)
                out.append(0x80 | (k - 1))
                out += pixel
                n -= k
        if raw_start >= 0:
            _emit_raw(out, row_bytes, raw_start, width)
    path.write_bytes(bytes(out))


def _row_runs(row_bytes: bytes, width: int) -> list[tuple[int, int]]:
    """1 行の中で同じ色が続く区間を (開始位置, 画素数) の一覧で返す (numpy を使わない版)。"""
    if row_bytes == row_bytes[:4] * width:
        return [(0, width)]  # 行全体が同じ色 (大半の行は透明)
    runs = []
    pos = 0
    for _, group in groupby(memoryview(row_bytes).cast("I")):
        n = sum(1 for _ in group)
        runs.append((pos, n))
        pos += n
    return runs


def _emit_raw(out: bytearray, row_bytes: bytes, start: int, end: int) -> None:
    """[start, end) の画素を非圧縮パケット (最大 128 画素) で書き出す。"""
    while start < end:
        k = min(end - start, 128)
        out.append(k - 1)
        out += row_bytes[start * 4:(start + k) * 4]
        start += k


def write_tgf(
    sections: list[tuple[int, list[dict]]], path: Path, *, by_codepoint: bool
) -> None:
    """.tgf を書き出す。

    by_codepoint=True: 拡張形式 (GLYPH cp x y w sl sr) でコードポイント明示。
                       パッチ済み SimpleGraphic (codepoint-keyed map) が必須。
    by_codepoint=False: 旧形式 (GLYPH x y w sl sr) で出現順=コードポイント。
                        ASCII 範囲 (0-127) のみ対応の既存バイナリ互換。
    """
    lines: list[str] = []
    if by_codepoint:
        lines.append("# Extended TGF: each GLYPH starts with Unicode codepoint")
        lines.append("# Format: GLYPH codepoint x y width spacingLeft spacingRight;")
        lines.append("# Requires patched SimpleGraphic.dll (codepoint-keyed glyph map)")
        lines.append("")
    for height, placements in sections:
        lines.append(f"HEIGHT {height};")
        for p in placements:
            cp = p["codepoint"]
            ch_repr = p["char"] if 0x20 <= cp < 0x7F else f"U+{cp:04X}"
            if by_codepoint:
                lines.append(
                    f"GLYPH {cp:5d} {p['x']:4d} {p['y']:4d} {p['w']:3d} {p['sl']:2d} {p['sr']:2d}; "
                    f"// {ch_repr}"
                )
            else:
                lines.append(
                    f"GLYPH {p['x']:4d} {p['y']:4d} {p['w']:3d} {p['sl']:2d} {p['sr']:2d}; "
                    f"// {cp} ({ch_repr})"
                )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="日本語ビットマップフォント生成")
    parser.add_argument("--name", default="NotoSansJP",
                        help="出力ファイル名のプレフィックス。例: 'Liberation Sans' で既存フォントを置換可能")
    parser.add_argument("--ttf", default="C:/Windows/Fonts/NotoSansJP-VF.ttf",
                        help="入力TTFパス（存在しなければ msgothic.ttc にフォールバック）")
    parser.add_argument("--lang-dir", default="../../src/Data/Lang",
                        help="翻訳ファイル群のディレクトリ。ここから使用文字を自動抽出")
    parser.add_argument("--ttf-size-offset", type=int, default=2,
                        help="TTF描画サイズを HEIGHT より N ピクセル小さく描く (日本語が大きく見えるのを補正)")
    parser.add_argument("--weight", type=int, default=500,
                        help="可変フォントの太さ (wght)。NotoSansJP-VF は指定しないと 100 (Thin) になり、"
                             "細く薄い表示になる。既定は 500 (Medium)")
    parser.add_argument("--all-fonts", action="store_true",
                        help="PoB が使う全7フォント (Liberation Sans / Liberation Sans Bold / "
                             "Bitstream Vera Sans Mono / Fontin / Fontin Italic / Fontin SmallCaps / "
                             "Fontin SmallCaps Italic) を一括生成。--name は無視される")
    args = parser.parse_args()

    ttf_path = Path(args.ttf)
    if not ttf_path.exists():
        ttf_path = Path("C:/Windows/Fonts/msgothic.ttc")
    out_dir = Path(__file__).parent / "output"
    out_dir.mkdir(exist_ok=True)

    # 翻訳ファイルから使用文字を抽出
    lang_dir = (Path(__file__).parent / args.lang_dir).resolve()
    lang_chars = collect_chars_from_lang_files(lang_dir)
    # Data/Lang 以外 (アイテム名対応表など) で使われる文字も含める
    lang_chars |= collect_chars_from_src(lang_dir.parent.parent)
    # IME 入力用に常用漢字も含める
    lang_chars |= load_joyo_kanji(Path(__file__).parent / "joyo_kanji.txt")

    # 重複排除しつつ ASCII ベース → 翻訳由来文字 の順で連結
    seen: set[str] = set()
    combined: list[str] = []
    for ch in BASE_CHARSET:
        if ch not in seen:
            seen.add(ch)
            combined.append(ch)
    # 翻訳由来でベース未収録の文字を追加（コードポイント順で安定化）
    for ch in sorted(lang_chars, key=ord):
        if ch not in seen:
            seen.add(ch)
            combined.append(ch)
    # 縦位置 (y_offset) は、ここまでの字だけで決める。入力用の記号には背の高い字 (罫線など) があり、
    # 含めると既存の字がすべて下にずれて下端が切れる
    layout_charset = "".join(combined)
    # IME で打てる記号類を末尾に足す (TTF に字形が無いものは除く)
    probe_font = ImageFont.truetype(str(ttf_path), 32)
    input_chars, input_missing = split_missing_glyphs(collect_input_chars() - seen, probe_font)
    for ch in sorted(input_chars, key=ord):
        seen.add(ch)
        combined.append(ch)
    charset = "".join(combined)

    print(f"日本語フォント生成プロトタイプ")
    print(f"  出力名: {args.name}")
    print(f"  TTF: {ttf_path}")
    print(f"  ベース文字数: {len(BASE_CHARSET)}")
    print(f"  翻訳由来追加文字: {len(lang_chars - set(BASE_CHARSET))} ({lang_dir})")
    print(f"  入力用の記号類と第一水準の漢字: {len(input_chars)}")
    if input_missing:
        print(f"  TTF に字形が無く除いた字: {len(input_missing)} "
              + " ".join(f"U+{ord(ch):04X}" for ch in sorted(input_missing, key=ord)))
    print(f"  合計文字数: {len(charset)}")
    print()

    sections: list[tuple[int, list[dict]]] = []
    for height in FONT_SIZES:
        # アトラスサイズ: 1500 グリフ規模を想定して各サイズで十分余裕を取る
        # 経験則:
        #   HEIGHT 10/12: 1500 グリフ × 約12px幅 → 18000px → 512px だと 35行 = 余裕
        #   HEIGHT 14: 14px幅で 1500 → 21000px → 512だと厳しい (実測 OOM) → 1024
        #   HEIGHT 16-28: 1024 で十分か中サイズ境界。28 でも OOM 報告あり → 2048
        #   HEIGHT 32-: 2048 必須
        #   HEIGHT 56/64: 2048 でも溢れる場合あり → 4096 (GL_MAX_TEXTURE_SIZE 要確認)
        if height >= 56:
            atlas_size = 4096
        elif height >= 26:
            atlas_size = 2048
        elif height >= 12:
            atlas_size = 1024
        else:
            atlas_size = 512
        # 日本語フォントは Latin フォントより視覚的に大きく見えるため、TTF サイズを少し縮める
        ttf_size = max(height - args.ttf_size_offset, 6)
        font = ImageFont.truetype(str(ttf_path), ttf_size)
        try:
            font.set_variation_by_axes([args.weight])
        except OSError:
            pass  # 可変フォントでない (msgothic.ttc へのフォールバック時など)
        y_offset = pick_y_offset(layout_charset, font)
        atlas, placements = pack_glyphs(charset, font, height, atlas_size, y_offset=y_offset, lowerable=input_chars)
        # 収まらなければアトラスを 2 倍にして詰め直す (上の表は最小サイズ)
        while len(placements) < len(charset):
            if atlas_size >= 8192:
                raise SystemExit(f"HEIGHT {height}: 8192x8192 に収まらない ({len(placements)}/{len(charset)})")
            atlas_size *= 2
            atlas, placements = pack_glyphs(charset, font, height, atlas_size, y_offset=y_offset, lowerable=input_chars)

        tga_path = out_dir / f"{args.name}.{height}.tga"
        write_tga_rle(atlas, tga_path)
        sections.append((height, placements))
        print(
            f"  HEIGHT {height:2d}: {len(placements):4d}グリフ → "
            f"{tga_path.name} ({tga_path.stat().st_size // 1024}KB, {atlas_size}x{atlas_size})"
        )

    tgf_path = out_dir / f"{args.name}.tgf"
    write_tgf(sections, tgf_path, by_codepoint=True)

    # --all-fonts 指定時、他のフォント名には .tgf だけを置き、先頭の "TEXTURE <name>;" で
    # このフォントの .tga を共有させる（フォーク版 SimpleGraphic.dll が同じ画像を 1 回だけ読み込む）。
    # 視覚的差別化（Bold/Italic/SmallCaps）は失われるが、tofu は完全に消える
    if args.all_fonts:
        all_font_names = [
            "Liberation Sans",
            "Liberation Sans Bold",
            "Bitstream Vera Sans Mono",
            "Fontin",
            "Fontin Italic",
            "Fontin SmallCaps",
            "Fontin SmallCaps Italic",
        ]
        print()
        print(f"  --all-fonts: 他の6フォントは '{args.name}' の画像を共有")
        tgf_text = tgf_path.read_text(encoding="utf-8")
        for other_name in all_font_names:
            if other_name == args.name:
                continue
            (out_dir / f"{other_name}.tgf").write_text(
                f"TEXTURE {args.name};\n" + tgf_text, encoding="utf-8"
            )
            # 以前の生成で複製していた画像は不要なので消す
            for height in FONT_SIZES:
                (out_dir / f"{other_name}.{height}.tga").unlink(missing_ok=True)
            print(f"    → {other_name}.tgf (TEXTURE {args.name})")
    print()
    print(f"  メタデータ: {tgf_path.name} ({tgf_path.stat().st_size // 1024}KB)")
    print()
    print("生成完了。FINDINGS.md でレンダラ改修案を確認のこと。")


if __name__ == "__main__":
    main()
