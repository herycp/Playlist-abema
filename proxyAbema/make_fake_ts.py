from pathlib import Path
import argparse
import math
import shutil
import subprocess

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_IMAGE_PATH = SCRIPT_DIR / "cm_notice.png"
DEFAULT_TS_PATH = SCRIPT_DIR / "cm_fake.ts"

CM_TITLE = "CM BREAK"
CM_MESSAGE = "Please wait, CM is in progress"
CM_SUBTEXT = "Broadcast will resume shortly"


def _draw_bitmap_text(
    draw,
    text: str,
    start_x: int,
    start_y: int,
    scale: int = 3,
    fill=(255, 255, 255),
    shadow=(0, 0, 0),
):
    font_8x8 = {
        " ": ["00000000", "00000000", "00000000", "00000000", "00000000", "00000000", "00000000", "00000000"],
        ",": ["00000000", "00000000", "00000000", "00000000", "00000000", "00011000", "00011000", "00110000"],
        ".": ["00000000", "00000000", "00000000", "00000000", "00000000", "00011000", "00011000", "00000000"],
        "-": ["00000000", "00000000", "00000000", "01111110", "00000000", "00000000", "00000000", "00000000"],
        "!": ["00011000", "00011000", "00011000", "00011000", "00011000", "00000000", "00011000", "00000000"],
        "A": ["00011000", "00111100", "01100110", "01100110", "01111110", "01100110", "01100110", "00000000"],
        "B": ["01111100", "01100110", "01100110", "01111100", "01100110", "01100110", "01111100", "00000000"],
        "C": ["00111100", "01100110", "01100000", "01100000", "01100000", "01100110", "00111100", "00000000"],
        "E": ["01111110", "01100000", "01100000", "01111100", "01100000", "01100000", "01111110", "00000000"],
        "G": ["00111100", "01100110", "01100000", "01101110", "01100110", "01100110", "00111110", "00000000"],
        "H": ["01100110", "01100110", "01100110", "01111110", "01100110", "01100110", "01100110", "00000000"],
        "I": ["01111110", "00011000", "00011000", "00011000", "00011000", "00011000", "01111110", "00000000"],
        "K": ["01100110", "01101100", "01111000", "01110000", "01111000", "01101100", "01100110", "00000000"],
        "L": ["01100000", "01100000", "01100000", "01100000", "01100000", "01100000", "01111110", "00000000"],
        "M": ["01100010", "01110110", "01111110", "01101110", "01100110", "01100110", "01100110", "00000000"],
        "N": ["01100110", "01110110", "01111110", "01111110", "01101110", "01100110", "01100110", "00000000"],
        "O": ["00111100", "01100110", "01100110", "01100110", "01100110", "01100110", "00111100", "00000000"],
        "P": ["01111100", "01100110", "01100110", "01111100", "01100000", "01100000", "01100000", "00000000"],
        "R": ["01111100", "01100110", "01100110", "01111100", "01111000", "01101100", "01100110", "00000000"],
        "S": ["00111110", "01100000", "01100000", "00111100", "00000110", "00000110", "01111100", "00000000"],
        "T": ["01111110", "00011000", "00011000", "00011000", "00011000", "00011000", "00011000", "00000000"],
        "U": ["01100110", "01100110", "01100110", "01100110", "01100110", "01100110", "00111100", "00000000"],
        "W": ["01100110", "01100110", "01100110", "01101110", "01111110", "01110110", "01100010", "00000000"],
        "a": ["00000000", "00000000", "00111100", "00000110", "00111110", "01100110", "00111110", "00000000"],
        "c": ["00000000", "00000000", "00111100", "01100110", "01100000", "01100110", "00111100", "00000000"],
        "d": ["00000110", "00000110", "00111110", "01100110", "01100110", "01100110", "00111110", "00000000"],
        "e": ["00000000", "00000000", "00111100", "01100110", "01111110", "01100000", "00111100", "00000000"],
        "g": ["00000000", "00000000", "00111110", "01100110", "01100110", "00111110", "00000110", "00111100"],
        "h": ["01100000", "01100000", "01111100", "01100110", "01100110", "01100110", "01100110", "00000000"],
        "i": ["00011000", "00000000", "00111000", "00011000", "00011000", "00011000", "00111100", "00000000"],
        "l": ["00111000", "00011000", "00011000", "00011000", "00011000", "00011000", "00111100", "00000000"],
        "n": ["00000000", "00000000", "01111100", "01100110", "01100110", "01100110", "01100110", "00000000"],
        "o": ["00000000", "00000000", "00111100", "01100110", "01100110", "01100110", "00111100", "00000000"],
        "p": ["00000000", "00000000", "01111100", "01100110", "01111100", "01100000", "01100000", "00000000"],
        "r": ["00000000", "00000000", "01110110", "01101100", "01100000", "01100000", "01100000", "00000000"],
        "s": ["00000000", "00000000", "00111110", "01100000", "00111100", "00000110", "01111100", "00000000"],
        "t": ["00010000", "00110000", "01111100", "00110000", "00110000", "00110110", "00011100", "00000000"],
        "w": ["00000000", "00000000", "01100110", "01100110", "01101110", "01111110", "01100110", "00000000"],
        "y": ["00000000", "00000000", "01100110", "01100110", "01100110", "00111110", "00000110", "01111100"],
    }

    cursor_x = start_x
    char_step = 8 * scale
    for ch in text:
        glyph = font_8x8.get(ch) or font_8x8.get(ch.upper()) or font_8x8.get(ch.lower())
        if glyph is not None:
            for r_idx, row in enumerate(glyph):
                for c_idx, bit in enumerate(row):
                    if bit == "1":
                        x0 = cursor_x + c_idx * scale
                        y0 = start_y + r_idx * scale
                        if shadow is not None:
                            draw.rectangle(
                                [x0 + 2, y0 + 2, x0 + scale + 1, y0 + scale + 1],
                                fill=shadow,
                            )
                        draw.rectangle(
                            [x0, y0, x0 + scale - 1, y0 + scale - 1],
                            fill=fill,
                        )
        cursor_x += char_step


def generate_attractive_cm_image(output_path: Path = DEFAULT_IMAGE_PATH) -> Path:
    """Membuat gambar pemberitahuan CM yang menarik (gradient + aksen neon + teks jelas)."""
    from PIL import Image, ImageDraw

    w, h = 1280, 720
    img = Image.new("RGB", (w, h), (10, 15, 29))
    px = img.load()

    # Gradient diagonal gelap elegan + efek cahaya halus di tengah
    cx, cy = w * 0.5, h * 0.5
    max_dist = math.hypot(cx, cy)
    for y in range(h):
        ny = y / max(1, h - 1)
        for x in range(w):
            nx = x / max(1, w - 1)
            base_r = int(12 + 16 * (0.5 * nx + 0.5 * ny))
            base_g = int(18 + 24 * (0.3 * nx + 0.7 * ny))
            base_b = int(36 + 44 * (0.7 * nx + 0.3 * ny))

            glow = max(0.0, 1.0 - (math.hypot(x - cx, y - cy) / (max_dist * 0.72)))
            glow = glow ** 2

            r = min(255, base_r + int(22 * glow))
            g = min(255, base_g + int(56 * glow))
            b = min(255, base_b + int(95 * glow))
            px[x, y] = (r, g, b)

    draw = ImageDraw.Draw(img)

    # Garis dekoratif sudut & bingkai luar
    margin = 28
    draw.rectangle(
        [margin, margin, w - margin, h - margin],
        outline=(45, 95, 165),
        width=3,
    )

    # Panel kartu tengah
    card_x0, card_y0 = 130, 185
    card_x1, card_y1 = w - 130, h - 185
    draw.rectangle(
        [card_x0 + 8, card_y0 + 10, card_x1 + 8, card_y1 + 10],
        fill=(5, 8, 16),
    )
    draw.rectangle(
        [card_x0, card_y0, card_x1, card_y1],
        fill=(16, 25, 46),
        outline=(64, 178, 255),
        width=4,
    )

    # Strip aksen atas kartu
    draw.rectangle(
        [card_x0 + 4, card_y0 + 4, card_x1 - 4, card_y0 + 14],
        fill=(0, 200, 255),
    )

    # Badge "CM BREAK" di kiri atas kartu
    badge_x0, badge_y0 = card_x0 + 36, card_y0 + 36
    badge_scale = 3
    badge_w = len(CM_TITLE) * 8 * badge_scale + 28
    badge_h = 8 * badge_scale + 16
    draw.rectangle(
        [badge_x0, badge_y0, badge_x0 + badge_w, badge_y0 + badge_h],
        fill=(255, 184, 0),
    )
    _draw_bitmap_text(
        draw,
        CM_TITLE,
        badge_x0 + 14,
        badge_y0 + 8,
        scale=badge_scale,
        fill=(15, 20, 32),
        shadow=None,
    )

    # Teks utama: "Please wait, CM is in progress"
    main_scale = 4
    main_w = len(CM_MESSAGE) * 8 * main_scale
    main_x = (w - main_w) // 2
    main_y = card_y0 + 125
    _draw_bitmap_text(
        draw,
        CM_MESSAGE,
        main_x,
        main_y,
        scale=main_scale,
        fill=(245, 250, 255),
        shadow=(5, 10, 20),
    )

    # Garis pemisah & subteks
    line_y = main_y + (8 * main_scale) + 26
    draw.line([(card_x0 + 40, line_y), (card_x1 - 40, line_y)], fill=(45, 95, 165), width=2)

    sub_scale = 2
    sub_w = len(CM_SUBTEXT) * 8 * sub_scale
    sub_x = (w - sub_w) // 2
    sub_y = line_y + 20
    _draw_bitmap_text(
        draw,
        CM_SUBTEXT,
        sub_x,
        sub_y,
        scale=sub_scale,
        fill=(145, 205, 255),
        shadow=(5, 10, 20),
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, format="PNG")
    return output_path


def image_to_mpegts(image_path: Path, ts_path: Path = DEFAULT_TS_PATH, duration: int = 3) -> Path:
    """Mengonversi file gambar yang ada di folder skrip menjadi segmen MPEG-TS (.ts)."""
    if not image_path.is_file():
        raise FileNotFoundError(f"Gambar tidak ditemukan: {image_path}")

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg tidak ditemukan di PATH. Pasang dulu dengan: pkg install ffmpeg")

    tmp_ts = ts_path.with_suffix(f".tmp.{ts_path.name}")
    cmd = [
        ffmpeg_bin,
        "-y",
        "-loglevel",
        "error",
        "-loop",
        "1",
        "-framerate",
        "15",
        "-i",
        str(image_path),
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=stereo",
        "-t",
        str(max(1, duration)),
        "-vf",
        "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-tune",
        "stillimage",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        "600k",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-f",
        "mpegts",
        str(tmp_ts),
    ]

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0 or not tmp_ts.is_file():
        if tmp_ts.exists():
            tmp_ts.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg gagal membuat TS: {proc.stderr.strip()}")

    data = tmp_ts.read_bytes()
    if len(data) < 188 or data[0] != 0x47:
        tmp_ts.unlink(missing_ok=True)
        raise RuntimeError("Hasil output bukan MPEG-TS yang valid")

    tmp_ts.replace(ts_path)
    return ts_path


def main():
    parser = argparse.ArgumentParser(
        description="Buat gambar pemberitahuan CM yang menarik lalu konversi menjadi file .ts."
    )
    parser.add_argument(
        "--image",
        default=str(DEFAULT_IMAGE_PATH),
        help=f"Path gambar sumber/output (default: {DEFAULT_IMAGE_PATH})",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_TS_PATH),
        help=f"Path file .ts output (default: {DEFAULT_TS_PATH})",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=3,
        help="Durasi klip .ts dalam detik (default: 3)",
    )
    parser.add_argument(
        "--no-generate-image",
        action="store_true",
        help="Lewati pembuatan gambar baru dan pakai gambar yang sudah ada di --image",
    )
    args = parser.parse_args()

    img_path = Path(args.image)
    if not img_path.is_absolute():
        img_path = SCRIPT_DIR / img_path

    ts_path = Path(args.output)
    if not ts_path.is_absolute():
        ts_path = SCRIPT_DIR / ts_path

    if not args.no_generate_image:
        generated = generate_attractive_cm_image(img_path)
        print(f"[OK] Gambar dibuat : {generated}")
    else:
        print(f"[INFO] Memakai gambar : {img_path}")

    ts_file = image_to_mpegts(img_path, ts_path=ts_path, duration=args.duration)
    print(f"[OK] Fake TS dibuat : {ts_file} ({ts_file.stat().st_size} bytes)")


if __name__ == "__main__":
    main()

