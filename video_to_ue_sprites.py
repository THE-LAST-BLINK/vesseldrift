#!/usr/bin/env python3
"""
Video-to-Unreal Engine (Paper2D) Sprite Converter
=================================================
Converts green-screen character animation videos (e.g. from Google Flow)
into transparent, bottom-aligned individual PNG sprites, uniform sprite sheets
(+ TexturePacker JSON), and a ready-to-import Unreal Engine ZIP package.

Requirements:
    pip install opencv-python pillow numpy scipy

Usage Examples:
    # Convert a single video (auto-detects loop, outputs 12 frames)
    python video_to_ue_sprites.py walk.mp4

    # Convert multiple videos into one unified UE pack with matching cell sizes
    python video_to_ue_sprites.py run.mp4 walk_down.mp4 walk_up.mp4 idle.mp4

    # Convert all .mp4 files in a folder with 8 frames for idle
    python video_to_ue_sprites.py --input-dir ./videos --frames 12

    # Specify custom frame counts per video (name=count)
    python video_to_ue_sprites.py run.mp4 idle.mp4 --frames 12 --override idle=8
"""

import argparse
import json
import os
import re
import zipfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage


def sanitize_name(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", stem).strip("_")
    return stem or "animation"


def detect_loop_end(frames: list[np.ndarray], min_frame: int = 15, max_frame: int | None = None) -> int:
    """Find the frame index after `min_frame` that best matches frame 0 for a seamless loop."""
    n = len(frames)
    if n <= min_frame + 2:
        return n - 1

    hi = min(n - 1, max_frame) if max_frame else n - 1
    h, w = frames[0].shape[:2]
    # Focus comparison on the central 60% of the frame to ignore corner watermarks
    y1, y2 = int(h * 0.1), int(h * 0.9)
    x1, x2 = int(w * 0.2), int(w * 0.8)
    f0 = frames[0][y1:y2, x1:x2].astype(np.float32)

    best_idx = n - 1
    best_mae = float("inf")
    for i in range(min_frame, hi + 1):
        fi = frames[i][y1:y2, x1:x2].astype(np.float32)
        mae = float(np.mean(np.abs(f0 - fi)))
        if mae < best_mae:
            best_mae = mae
            best_idx = i
    return best_idx


def remove_green_bg_bgr(
    bgr: np.ndarray,
    green_threshold: float = 45.0,
    min_green_val: float = 80.0,
    mask_bottom_right_watermark: bool = True,
) -> np.ndarray:
    """Chroma-key green background with 2px edge alpha-matting and green despill."""
    rgb = bgr[:, :, ::-1].astype(np.float32)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    max_rb = np.maximum(r, b)
    green_excess = g - max_rb

    bg_core = (green_excess > green_threshold) & (g > min_green_val)

    # Optionally suppress the small bottom-right AI watermark area
    if mask_bottom_right_watermark:
        h, w = bg_core.shape
        bg_core[int(h * 0.80) :, int(w * 0.85) :] = True

    # Preserve tiny interior highlights (e.g. goggle reflections) that aren't true green screen
    labeled, num_features = ndimage.label(bg_core)
    keep_fg = np.zeros_like(bg_core)
    for i in range(1, num_features + 1):
        comp = labeled == i
        if comp.sum() < 50 and green_excess[comp].mean() < 100:
            keep_fg |= comp
    bg_mask = bg_core & (~keep_fg)

    # 2px dilation for edge anti-aliasing and despill
    bg_dilated = ndimage.binary_dilation(bg_mask, iterations=2)
    edge_zone = bg_dilated & (~bg_mask)

    alpha = np.where(bg_mask, 0.0, 255.0)
    alpha = np.where(
        edge_zone & (green_excess > 10.0),
        np.clip(255.0 * (1.0 - (green_excess - 10.0) / 40.0), 0.0, 255.0),
        alpha,
    )

    despill_mask = edge_zone & (g > max_rb)
    g_new = np.where(despill_mask, max_rb, g)

    return np.clip(np.stack([r, g_new, b, alpha], axis=-1), 0, 255).astype(np.uint8)


def extract_largest_character_crop(rgba: np.ndarray) -> np.ndarray:
    """Crop tightly around the character while ignoring stray 1-2px noise."""
    opaque = rgba[:, :, 3] > 20
    # Remove tiny isolated specks (< 30 px) before computing bounding box
    labeled, num_features = ndimage.label(opaque)
    if num_features > 1:
        sizes = ndimage.sum(opaque, labeled, range(1, num_features + 1))
        clean_opaque = np.zeros_like(opaque)
        for idx, sz in enumerate(sizes, start=1):
            if sz >= 30:
                clean_opaque |= labeled == idx
        if clean_opaque.any():
            opaque = clean_opaque

    ys, xs = np.where(opaque)
    if len(ys) == 0:
        return rgba
    return rgba[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]


def choose_grid(n_frames: int) -> tuple[int, int]:
    """Pick a clean (cols, rows) grid layout for a given frame count."""
    if n_frames <= 4:
        return n_frames, 1
    if n_frames <= 8:
        return (n_frames + 1) // 2, 2
    if n_frames == 12:
        return 6, 2
    cols = int(np.ceil(np.sqrt(n_frames * 1.5)))
    rows = int(np.ceil(n_frames / cols))
    return cols, rows


def process_videos(
    video_paths: list[Path],
    output_dir: Path,
    default_frames: int = 12,
    overrides: dict[str, int] | None = None,
    green_threshold: float = 45.0,
    keep_watermark_corner: bool = False,
    make_zip: bool = True,
) -> Path:
    overrides = overrides or {}
    all_crops: dict[str, list[np.ndarray]] = {}
    global_max_w, global_max_h = 0, 0

    for vpath in video_paths:
        name = sanitize_name(vpath.name)
        n_frames = overrides.get(name, overrides.get(vpath.stem, default_frames))

        cap = cv2.VideoCapture(str(vpath))
        if not cap.isOpened():
            raise RuntimeError(f"Could not open video: {vpath}")
        raw_frames = []
        while True:
            ret, fr = cap.read()
            if not ret:
                break
            raw_frames.append(fr)
        cap.release()

        if not raw_frames:
            raise RuntimeError(f"No frames read from video: {vpath}")

        loop_end = detect_loop_end(raw_frames)
        indices = np.linspace(0, loop_end, n_frames, endpoint=False).round().astype(int)

        crops = []
        for idx in indices:
            rgba = remove_green_bg_bgr(
                raw_frames[idx],
                green_threshold=green_threshold,
                mask_bottom_right_watermark=not keep_watermark_corner,
            )
            crop = extract_largest_character_crop(rgba)
            ch, cw = crop.shape[:2]
            global_max_w = max(global_max_w, cw)
            global_max_h = max(global_max_h, ch)
            crops.append(crop)

        all_crops[name] = crops
        print(f"[{name}] {len(crops)} frames sampled from 0..{loop_end} (of {len(raw_frames)} total)")

    # Round universal cell size up to multiples of 16 with generous padding
    cell_w = ((global_max_w + 48 + 15) // 16) * 16
    cell_h = ((global_max_h + 32 + 15) // 16) * 16
    bottom_pad = 16
    print(f"Universal sprite cell size: {cell_w} x {cell_h}")

    output_dir.mkdir(parents=True, exist_ok=True)
    guide_lines = [
        "Unreal Engine (Paper2D) Sprite Pack",
        "===================================",
        f"Universal Cell Size: {cell_w} x {cell_h} px (bottom-center aligned)",
        "",
        "Animations:",
    ]

    for name, crops in all_crops.items():
        n_frames = len(crops)
        cols, rows = choose_grid(n_frames)

        anim_dir = output_dir / name
        ind_dir = anim_dir / "individual_sprites"
        sheet_dir = anim_dir / "spritesheet"
        ind_dir.mkdir(parents=True, exist_ok=True)
        sheet_dir.mkdir(parents=True, exist_ok=True)

        aligned_frames = []
        for crop in crops:
            ch, cw = crop.shape[:2]
            upper_h = max(1, int(ch * 0.35))
            _, ux = np.where(crop[:upper_h, :, 3] > 20)
            anchor_x = float(ux.mean()) if len(ux) > 0 else cw / 2.0

            paste_x = int(round((cell_w // 2) - anchor_x))
            paste_y = cell_h - bottom_pad - ch
            paste_x = max(0, min(cell_w - cw, paste_x))
            paste_y = max(0, min(cell_h - ch, paste_y))

            cell = Image.new("RGBA", (cell_w, cell_h), (0, 0, 0, 0))
            cell.paste(Image.fromarray(crop, "RGBA"), (paste_x, paste_y))
            aligned_frames.append(cell)

        for idx, frame_img in enumerate(aligned_frames, start=1):
            frame_img.save(ind_dir / f"{name}_{idx:02d}.png")

        sheet_w = cols * cell_w
        sheet_h = rows * cell_h
        sheet = Image.new("RGBA", (sheet_w, sheet_h), (0, 0, 0, 0))
        tp_frames = {}

        for idx, frame_img in enumerate(aligned_frames):
            r_i = idx // cols
            c_i = idx % cols
            px, py = c_i * cell_w, r_i * cell_h
            sheet.paste(frame_img, (px, py))
            tp_frames[f"{name}_{idx + 1:02d}.png"] = {
                "frame": {"x": px, "y": py, "w": cell_w, "h": cell_h},
                "rotated": False,
                "trimmed": False,
                "spriteSourceSize": {"x": 0, "y": 0, "w": cell_w, "h": cell_h},
                "sourceSize": {"w": cell_w, "h": cell_h},
                "pivot": {"x": 0.5, "y": 1.0},
            }

        sheet_filename = f"{name}_{cols}x{rows}.png"
        sheet.save(sheet_dir / sheet_filename)
        with open(sheet_dir / f"{name}_{cols}x{rows}.json", "w", encoding="utf-8") as jf:
            json.dump(
                {
                    "frames": tp_frames,
                    "meta": {
                        "app": "video_to_ue_sprites",
                        "version": "1.0",
                        "image": sheet_filename,
                        "format": "RGBA8888",
                        "size": {"w": sheet_w, "h": sheet_h},
                        "scale": "1",
                    },
                },
                jf,
                indent=2,
            )

        guide_lines.append(f"- {name}/ ({n_frames} frames, {cols}x{rows} grid)")

    guide_lines.extend(
        [
            "",
            "UE4 / UE5 Paper2D Quick Import:",
            "1. Drag PNGs from individual_sprites/ into Content Browser",
            f"   (or Extract Sprites in Grid mode: Cell Width = {cell_w}, Cell Height = {cell_h}).",
            "2. Right-click textures -> Sprite Actions -> Apply Paper2D Texture Settings.",
            "3. Right-click -> Sprite Actions -> Create Sprite -> Select all -> Create Flipbook.",
            "4. Mirror right-facing Flipbooks (Scale X = -1.0) for Left-facing movement.",
        ]
    )
    (output_dir / "UE_Import_Guide.txt").write_text("\n".join(guide_lines), encoding="utf-8")

    if make_zip:
        zip_path = output_dir.with_suffix(".zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for root, _, files_in in os.walk(output_dir):
                for fname in sorted(files_in):
                    full_path = Path(root) / fname
                    zf.write(full_path, full_path.relative_to(output_dir))
        print(f"Created ZIP: {zip_path}")
        return zip_path

    return output_dir


def main():
    parser = argparse.ArgumentParser(
        description="Convert green-screen character videos into Unreal Engine Paper2D sprites."
    )
    parser.add_argument("videos", nargs="*", help="Input .mp4 video file(s)")
    parser.add_argument("--input-dir", type=Path, help="Folder containing .mp4 videos")
    parser.add_argument(
        "--output", type=Path, default=Path("ue_sprites_output"), help="Output folder name"
    )
    parser.add_argument("--frames", type=int, default=12, help="Default frames per loop (default: 12)")
    parser.add_argument(
        "--override",
        action="append",
        default=[],
        help="Per-video frame count override, e.g. --override idle=8",
    )
    parser.add_argument(
        "--green-threshold",
        type=float,
        default=45.0,
        help="Chroma-key green excess threshold (default: 45.0)",
    )
    parser.add_argument(
        "--keep-watermark-corner",
        action="store_true",
        help="Disable automatic masking of bottom-right watermark corner",
    )
    parser.add_argument("--no-zip", action="store_true", help="Skip creating .zip archive")
    args = parser.parse_args()

    video_paths = [Path(v) for v in args.videos]
    if args.input_dir:
        video_paths.extend(sorted(args.input_dir.glob("*.mp4")))

    if not video_paths:
        parser.error("Provide at least one video file or --input-dir.")

    overrides = {}
    for item in args.override:
        if "=" not in item:
            parser.error(f"Invalid --override '{item}'. Use name=count.")
        k, v = item.split("=", 1)
        overrides[k.strip()] = int(v.strip())

    process_videos(
        video_paths=video_paths,
        output_dir=args.output,
        default_frames=args.frames,
        overrides=overrides,
        green_threshold=args.green_threshold,
        keep_watermark_corner=args.keep_watermark_corner,
        make_zip=not args.no_zip,
    )


if __name__ == "__main__":
    main()