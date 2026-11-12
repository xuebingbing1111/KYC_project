'''
生成教学模拟证件样张（M11 / DESIGN V1.0.7）

用途：为「资料内容校验」提供一组**完全虚构**的证件图片样本，杜绝
「随便上传一张图就能冒充身份证」。样张由本脚本用 Python 标准库
（zlib + struct）直接绘制 PNG，不依赖 Pillow / OCR / 任何外部服务，
也不含任何真实证件信息、真实姓名或完整证件号。

产物（三处保持同步，一次运行全部刷新）：
- backend/integrations/data/teaching_id_samples/*.png   后端识别用的字节源
- backend/integrations/data/teaching_samples.json      样张登记表（含 SHA-256 与虚构字段）
- frontend/public/teaching-samples/*.png           前端「下载教学样张」入口

安全边界（DESIGN.md §10）：
- 全部字段虚构、显式标注「教学模拟」；证件号只允许出现掩码；
- 这是**确定性样张识别**，不是证件真伪鉴定，OCR 成功 ≠ 身份真实；
- 检验服务异常一律降级人工核验，绝不默认 PASS。
'''
from __future__ import annotations

import hashlib
import json
import struct
import zlib
from pathlib import Path

# 5x7 点阵字模：只用 ASCII，避免引入字体文件或中文点阵（保持零依赖）。
# 每行 5 位，'#' 表示点亮；用 '/' 分隔 7 行，运行时拆开。
_FONT = {
    "A": ".###./#...#/#...#/#####/#...#/#...#/#...#",
    "B": "####./#...#/#...#/####./#...#/#...#/####.",
    "C": ".###./#...#/#..../#..../#..../#...#/.###.",
    "D": "####./#...#/#...#/#...#/#...#/#...#/####.",
    "E": "#####/#..../#..../####./#..../#..../#####",
    "F": "#####/#..../#..../####./#..../#..../#....",
    "G": ".###./#...#/#..../#.###/#...#/#...#/.###.",
    "H": "#...#/#...#/#...#/#####/#...#/#...#/#...#",
    "I": "#####/..#../..#../..#../..#../..#../#####",
    "J": "..###/...#./...#./...#./...#./#..#./.##..",
    "K": "#...#/#..#./#.#../##.../#.#../#..#./#...#",
    "L": "#..../#..../#..../#..../#..../#..../#####",
    "M": "#...#/##.##/#.#.#/#.#.#/#...#/#...#/#...#",
    "N": "#...#/##..#/#.#.#/#..##/#...#/#...#/#...#",
    "O": ".###./#...#/#...#/#...#/#...#/#...#/.###.",
    "P": "####./#...#/#...#/####./#..../#..../#....",
    "Q": ".###./#...#/#...#/#...#/#.#.#/#..#./.##.#",
    "R": "####./#...#/#...#/####./#.#../#..#./#...#",
    "S": ".####/#..../#..../.###./....#/....#/####.",
    "T": "#####/..#../..#../..#../..#../..#../..#..",
    "U": "#...#/#...#/#...#/#...#/#...#/#...#/.###.",
    "V": "#...#/#...#/#...#/#...#/#...#/.#.#./..#..",
    "W": "#...#/#...#/#...#/#.#.#/#.#.#/##.##/#...#",
    "X": "#...#/#...#/.#.#./..#../.#.#./#...#/#...#",
    "Y": "#...#/#...#/.#.#./..#../..#../..#../..#..",
    "Z": "#####/....#/...#./..#../.#.../#..../#####",
    "0": ".###./#...#/#..##/#.#.#/##..#/#...#/.###.",
    "1": "..#../.##../..#../..#../..#../..#../.###.",
    "2": ".###./#...#/....#/...#./..#../.#.../#####",
    "3": "####./....#/....#/.###./....#/....#/####.",
    "4": "...#./..##./.#.#./#..#./#####/...#./...#.",
    "5": "#####/#..../####./....#/....#/#...#/.###.",
    "6": ".###./#..../#..../####./#...#/#...#/.###.",
    "7": "#####/....#/...#./..#../.#.../.#.../.#...",
    "8": ".###./#...#/#...#/.###./#...#/#...#/.###.",
    "9": ".###./#...#/#...#/.####/....#/....#/.###.",
    " ": "...../...../...../...../...../...../.....",
    "-": "...../...../...../#####/...../...../.....",
    "/": "....#/....#/...#./..#../.#.../#..../#....",
    ".": "...../...../...../...../...../.##../.##..",
    "*": "...../#.#.#/.###./#####/.###./#.#.#/.....",
}

# 样张画布尺寸：宽高比 1.6，接近身份证卡面，肉眼一看就知道是「卡」而不是风景照。
_WIDTH, _HEIGHT = 480, 300

# 每张样张的定义：编号 / 文件 / 适用资料类型 / 中文标签 / 虚构字段。
# doc_name_mode=FROM_APPLICATION 表示证件姓名沿用申请表单（演示不因姓名而卡住）；
# OVERRIDE 则强制给出一个不同姓名，用来演示 KYC-004「姓名不一致」。
_SPECS = [
    {
        "sample_id": "SAMPLE-ID-FRONT-01", "file": "id_front_01.png",
        "doc_type": "ID_FRONT", "label": "教学模拟 · 身份证正面（正常）",
        "tag": "ID FRONT", "accent": (37, 99, 235),
        "fields": {"doc_name_mode": "FROM_APPLICATION", "doc_name_override": None,
                   "id_number_masked": "110101********1234", "doc_expired": False},
    },
    {
        "sample_id": "SAMPLE-ID-BACK-01", "file": "id_back_01.png",
        "doc_type": "ID_BACK", "label": "教学模拟 · 身份证反面（正常）",
        "tag": "ID BACK", "accent": (14, 116, 144),
        "fields": {"doc_name_mode": "FROM_APPLICATION", "doc_name_override": None,
                   "id_number_masked": "110101********1234", "doc_expired": False},
    },
    {
        "sample_id": "SAMPLE-ADDRESS-01", "file": "address_proof_01.png",
        "doc_type": "ADDRESS_PROOF", "label": "教学模拟 · 地址证明（正常）",
        "tag": "ADDRESS PROOF", "accent": (22, 163, 74),
        "fields": {"doc_name_mode": "FROM_APPLICATION", "doc_name_override": None,
                   "id_number_masked": "110101********5678", "doc_expired": False},
    },
    {
        "sample_id": "SAMPLE-ID-FRONT-EXPIRED", "file": "id_front_expired.png",
        "doc_type": "ID_FRONT", "label": "教学模拟 · 身份证正面（证件过期）",
        "tag": "EXPIRED", "accent": (217, 119, 6),
        "fields": {"doc_name_mode": "FROM_APPLICATION", "doc_name_override": None,
                   "id_number_masked": "110101********9012", "doc_expired": True},
    },
    {
        "sample_id": "SAMPLE-ID-FRONT-NAME-MISMATCH", "file": "id_front_name_mismatch.png",
        "doc_type": "ID_FRONT", "label": "教学模拟 · 身份证正面（姓名不一致）",
        "tag": "NAME MISMATCH", "accent": (124, 58, 237),
        "fields": {"doc_name_mode": "OVERRIDE", "doc_name_override": "陈演示（虚构）",
                   "id_number_masked": "110101********3456", "doc_expired": False},
    },
]


def _chunk(tag: bytes, payload: bytes) -> bytes:
    """按 PNG 规范拼一个数据块：长度 + 类型 + 内容 + CRC32（校验收尾）。"""
    return (struct.pack(">I", len(payload)) + tag + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))


def _encode_png(pixels: list[list[tuple[int, int, int]]]) -> bytes:
    """把 RGB 像素矩阵编码为 PNG 字节；color type=2（真彩、无 alpha）。"""
    raw = b"".join(
        b"\x00" + bytes(channel for pixel in row for channel in pixel)
        for row in pixels
    )
    return (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", struct.pack(">IIBBBBB", _WIDTH, _HEIGHT, 8, 2, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(raw, 9))
            + _chunk(b"IEND", b""))


def _blank(accent: tuple[int, int, int]) -> list[list[tuple[int, int, int]]]:
    """生成深空底 + 横向渐变的卡片背景，每张样张用不同强调色。"""
    pixels = []
    for y in range(_HEIGHT):
        t = y / _HEIGHT
        row = []
        for x in range(_WIDTH):
            k = x / _WIDTH
            # 底色由深蓝向强调色缓慢过渡；右侧留出「照片」区域的暗块。
            row.append((
                int(14 + accent[0] * 0.35 * k + 8 * t),
                int(22 + accent[1] * 0.35 * k + 8 * t),
                int(40 + accent[2] * 0.35 * k + 10 * t),
            ))
        pixels.append(row)
    return pixels


def _rect(pixels, x0: int, y0: int, x1: int, y1: int,
          color: tuple[int, int, int], fill: bool = False) -> None:
    """画实心矩形或 2px 描边矩形（用于卡面边框与字段占位线）。"""
    for y in range(max(0, y0), min(_HEIGHT, y1)):
        for x in range(max(0, x0), min(_WIDTH, x1)):
            on_fill = fill
            on_edge = (x < x0 + 2 or x >= x1 - 2 or y < y0 + 2 or y >= y1 - 2)
            if on_fill or on_edge:
                pixels[y][x] = color


def _text(pixels, x: int, y: int, text: str,
          color: tuple[int, int, int], scale: int = 3) -> None:
    """用 5x7 点阵把 ASCII 文本绘制到像素矩阵上（放大 scale 倍）。"""
    cursor = x
    for ch in text.upper():
        glyph = _FONT.get(ch, _FONT[" "]).split("/")
        for gy, line in enumerate(glyph):
            for gx, bit in enumerate(line):
                if bit != "#":
                    continue
                for dy in range(scale):
                    for dx in range(scale):
                        px, py = cursor + gx * scale + dx, y + gy * scale + dy
                        if 0 <= px < _WIDTH and 0 <= py < _HEIGHT:
                            pixels[py][px] = color
        cursor += 6 * scale


def _draw(spec: dict) -> bytes:
    """按一张样张的定义绘制卡面，返回 PNG 字节。"""
    accent = spec["accent"]
    pixels = _blank(accent)
    white = (235, 244, 255)
    dim = (150, 175, 210)

    # 卡面外框 + 右上角「照片」占位块 + 三条字段线，视觉上像一张证件卡。
    _rect(pixels, 16, 16, _WIDTH - 16, _HEIGHT - 16, accent, fill=False)
    _rect(pixels, _WIDTH - 140, 60, _WIDTH - 40, 170, (60, 82, 120), fill=True)
    for i in range(3):
        _rect(pixels, 40, 150 + i * 28, _WIDTH - 165, 158 + i * 28, dim, fill=True)

    _text(pixels, 36, 34, "TEACHING MOCK", white, scale=3)
    _text(pixels, 36, 78, "SAMPLE", accent, scale=4)
    _text(pixels, 36, 232, spec["tag"], white, scale=3)
    _text(pixels, 36, 264, "NOT A REAL ID - FICTIONAL DATA", dim, scale=2)
    _text(pixels, _WIDTH - 176, 186, "MOCK ONLY", dim, scale=2)
    return _encode_png(pixels)


def _verify_png(data: bytes) -> None:
    """自检：解析 chunk 与 CRC、解压 IDAT 并核对扫描线长度，证明产物是合法 PNG。"""
    assert data.startswith(b"\x89PNG\r\n\x1a\n"), "PNG 签名缺失"
    pos, idat = 8, b""
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        tag = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + length]
        crc = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])[0]
        assert crc == zlib.crc32(tag + payload) & 0xFFFFFFFF, f"{tag!r} CRC 校验失败"
        if tag == b"IDAT":
            idat += payload
        pos += 12 + length
    raw = zlib.decompress(idat)
    assert len(raw) == _HEIGHT * (1 + _WIDTH * 3), "扫描线长度不符"
    assert raw[0] == 0, "首行 filter 类型应为 None"


def main() -> dict:
    """生成全部样张、写登记表与前端公开副本，返回登记表内容。"""
    backend_dir = Path(__file__).resolve().parents[1]
    root_dir = backend_dir.parent
    sample_dir = backend_dir / "integrations" / "data" / "teaching_id_samples"
    public_dir = root_dir / "frontend" / "public" / "teaching-samples"
    sample_dir.mkdir(parents=True, exist_ok=True)
    public_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    for spec in _SPECS:
        data = _draw(spec)
        _verify_png(data)
        # 同一个字节同时写两处，保证前端下载与后端识别的哈希永远一致。
        (sample_dir / spec["file"]).write_bytes(data)
        (public_dir / spec["file"]).write_bytes(data)
        rows.append({
            "sample_id": spec["sample_id"],
            "file": spec["file"],
            "sha256": hashlib.sha256(data).hexdigest(),
            "doc_type": spec["doc_type"],
            "teaching_mock": True,
            "label": spec["label"],
            "fields": spec["fields"],
        })

    registry = {
        "version": "teaching-mock-v1",
        "note": "教学模拟样张登记表：全部字段虚构，仅用于课堂演示的内容校验；"
                "不接真实证件、OCR 或核验服务；OCR 成功 ≠ 身份真实。",
        "samples": rows,
    }
    registry_path = backend_dir / "integrations" / "data" / "teaching_samples.json"
    registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"生成 {len(rows)} 张教学模拟样张：{sample_dir}")
    print(f"登记表：{registry_path}")
    print(f"前端公开副本：{public_dir}")
    for row in rows:
        print(f"  {row['sample_id']:<34} {row['doc_type']:<14} {row['sha256'][:12]}…")
    return registry


if __name__ == "__main__":
    main()
