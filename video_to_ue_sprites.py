#!/usr/bin/env python3
"""
Video-to-Unreal Engine (Paper2D) Sprite Converter
=================================================
Removes ONLY the chroma-key green background from animation videos (e.g. Google Flow)
and keeps every remaining pixel, VFX of any color (blue, yellow, red, purple, white),
and spatial motion in its exact original position in the frame.

Automatically detects whether a video is a seamless loop (e.g. walk/run/idle) or a
one-shot action (e.g. casting ability, jump, hit) so you don't need extra flags.

Requirements:
    pip install opencv-python pillow numpy scipy

Usage Examples:
    # Auto-detects loop vs one-shot, removes green background only
    python video_to_ue_sprites.py your_video.mp4

    # Force one-shot (full video) or loop mode if needed
    python video_to_ue_sprites.py ability.mp4 --one-shot --frames 12
    python video_to_ue_sprites.py walk.mp4 --loop --frames 12

    # Optional: trim shared empty transparent borders across all frames (preserves all motion)
    python video_to_ue_sprites.py run.mp4 --trim

    # Convert multiple videos into one UE pack
    python video_to_ue_sprites.py run.mp4 walk_down.mp4 walk_up.mp4 idle.mp4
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


def detect_loop_end(
    frames: list[np.ndarray],
    min_frame: int = 15,
    max_frame: int | None = None,
    loop_mae_threshold: float = 9.0,
) -> tuple[int, bool]:
    """
    Find the frame index after `min_frame` that best matches frame 0.
    Returns (end_idx, is_loop). If no frame matches frame 0 within `loop_mae_threshold`,
    treats the video as a one-shot animation and returns (len(frames) - 1, False).
    """
    n = len(frames)
    if n <= min_frame + 2:
        return n - 1, False

    hi = min(n - 1, max_frame) if max_frame else n - 1
    h, w = frames[0].shape[:2]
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

    if best_mae > loop_mae_threshold:
        return n - 1, False
    return best_idx, True


def remove_green_bg_bgr(
    bgr: np.ndarray,
    green_threshold: float = 55.0,
    min_saturation: int = 120,
    min_value: int = 110,
    mask_bottom_right_watermark: bool = True,
) -> np.ndarray:
    """
    Color-agnostic HSV + RGB green-screen removal:
    Removes only true chroma-key green background while preserving all character
    colors and VFX of any hue (blue, cyan, yellow, gold, red, purple, white glow).
    """
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h_ch, s_ch, v_ch = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]

    rgb = bgr[:, :, ::-1].astype(np.float32)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    max_rb = np.maximum(r, b)
    green_excess = g - max_rb

    is_green_hue = (h_ch >= 45) & (h_ch <= 76)
    bg_core = (
        is_green_hue
        & (s_ch >= min_saturation)
        & (v_ch >= min_value)
        & (green_excess > green_threshold)
    )

    if mask_bottom_right_watermark:
        fh, fw = bg_core.shape
        bg_core[int(fh * 0.88) :, int(fw * 0.92) :] = True

    labeled, num_features = ndimage.label(bg_core)
    keep_fg = np.zeros_like(bg_core)
    for i in range(1, num_features + 1):
        comp = labeled == i
        if comp.sum() < 50 and green_excess[comp].mean() < 100:
            keep_fg |= comp
    bg_mask = bg_core & (~keep_fg)

    bg_dilated = ndimage.binary_dilation(bg_mask, iterations=2)
    edge_green_hue = (h_ch >= 42) & (h_ch <= 79)
    edge_zone = bg_dilated & (~bg_mask) & edge_green_hue

    alpha = np.where(bg_mask, 0.0, 255.0)
    alpha = np.where(
        edge_zone & (green_excess > 15.0),
        np.clip(255.0 * (1.0 - (green_excess - 15.0) / 45.0), 0.0, 255.0),
        alpha,
    )

    despill_mask = edge_zone & (g > max_rb)
    g_new = np.where(despill_mask, max_rb, g)

    return np.clip(np.stack([r, g_new, b, alpha], axis=-1), 0, 255).astype(np.uint8)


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
    green_threshold: float = 55.0,
    keep_watermark_corner: bool = False,
    mode: str = "auto",
    trim: bool = False,
    make_zip: bool = True,
) -> Path:
    overrides = overrides or {}
    all_rgba_frames: dict[str, list[np.ndarray]] = {}

    global_ymin, global_ymax = 10**9, -1
    global_xmin, global_xmax = 10**9, -1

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

        if mode == "one-shot":
            end_idx, is_loop = len(raw_frames) - 1, False
        elif mode == "loop":
            end_idx, _ = detect_loop_end(raw_frames, loop_mae_threshold=999.0)
            is_loop = True
        else:
            end_idx, is_loop = detect_loop_end(raw_frames)

        if is_loop:
            indices = np.linspace(0, end_idx, n_frames, endpoint=False).round().astype(int)
        else:
            indices = np.linspace(0, end_idx, n_frames, endpoint=True).round().astype(int)

        rgba_list = []
        for idx in indices:
            rgba = remove_green_bg_bgr(
                raw_frames[idx],
                green_threshold=green_threshold,
                mask_bottom_right_watermark=not keep_watermark_corner,
            )
            rgba_list.append(rgba)

            if trim:
                ys, xs = np.where(rgba[:, :, 3] > 10)
                if len(ys) > 0:
                    global_ymin = min(global_ymin, int(ys.min()))
                    global_ymax = max(global_ymax, int(ys.max()))
                    global_xmin = min(global_xmin, int(xs.min()))
                    global_xmax = max(global_xmax, int(xs.max()))

        all_rgba_frames[name] = rgba_list
        mode_str = "loop" if is_loop else "one-shot"
        print(f"[{name}] {len(rgba_list)} frames ({mode_str}) sampled from 0..{end_idx} (of {len(raw_frames)} total)")

    sample_h, sample_w = next(iter(all_rgba_frames.values()))[0].shape[:2]
    if trim and global_ymax >= global_ymin and global_xmax >= global_xmin:
        pad = 16
        y1 = max(0, global_ymin - pad)
        y2 = min(sample_h, global_ymax + 1 + pad)
        x1 = max(0, global_xmin - pad)
        x2 = min(sample_w, global_xmax + 1 + pad)
    else:
        y1, y2, x1, x2 = 0, sample_h, 0, sample_w

    cell_w = x2 - x1
    cell_h = y2 - y1
    print(f"Output sprite frame size: {cell_w} x {cell_h} (original motion preserved)")

    output_dir.mkdir(parents=True, exist_ok=True)
    guide_lines = [
        "Unreal Engine (Paper2D) Sprite Pack",
        "===================================",
        f"Frame Size: {cell_w} x {cell_h} px (original frame positions & motion preserved)",
        "",
        "Animations:",
    ]

    for name, rgba_list in all_rgba_frames.items():
        n_frames = len(rgba_list)
        cols, rows = choose_grid(n_frames)

        anim_dir = output_dir / name
        ind_dir = anim_dir / "individual_sprites"
        sheet_dir = anim_dir / "spritesheet"
        ind_dir.mkdir(parents=True, exist_ok=True)
        sheet_dir.mkdir(parents=True, exist_ok=True)

        pil_frames = []
        for idx, rgba in enumerate(rgba_list, start=1):
            sliced = rgba[y1:y2, x1:x2]
            frame_img = Image.fromarray(sliced, "RGBA")
            frame_img.save(ind_dir / f"{name}_{idx:02d}.png")
            pil_frames.append(frame_img)

        sheet_w = cols * cell_w
        sheet_h = rows * cell_h
        sheet = Image.new("RGBA", (sheet_w, sheet_h), (0, 0, 0, 0))
        tp_frames = {}

        for idx, frame_img in enumerate(pil_frames):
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
                "pivot": {"x": 0.5, "y": 0.5},
            }

        sheet_filename = f"{name}_{cols}x{rows}.png"
        sheet.save(sheet_dir / sheet_filename)
        with open(sheet_dir / f"{name}_{cols}x{rows}.json", "w", encoding="utf-8") as jf:
            json.dump(
                {
                    "frames": tp_frames,
                    "meta": {
                        "app": "video_to_ue_sprites",
                        "version": "1.4",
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
        description="Remove green background from character videos and export Unreal Engine Paper2D sprites."
    )
    parser.add_argument("videos", nargs="*", help="Input .mp4 video file(s)")
    parser.add_argument("--input-dir", type=Path, help="Folder containing .mp4 videos")
    parser.add_argument(
        "--output", type=Path, default=Path("ue_sprites_output"), help="Output folder name"
    )
    parser.add_argument("--frames", type=int, default=12, help="Default frames per animation (default: 12)")
    mode_grp = parser.add_mutually_exclusive_group()
    mode_grp.add_argument(
        "--one-shot",
        action="store_true",
        help="Force full-video sampling (for non-looping actions)",
    )
    mode_grp.add_argument(
        "--loop",
        action="store_true",
        help="Force loop detection",
    )
    parser.add_argument(
        "--trim",
        action="store_true",
        help="Trim shared empty transparent margins across all frames (preserves relative motion)",
    )
    parser.add_argument(
        "--override",
        action="append",
        default=[],
        help="Per-video frame count override, e.g. --override idle=8",
    )
    parser.add_argument(
        "--green-threshold",
        type=float,
        default=55.0,
        help="Chroma-key green excess threshold (default: 55.0)",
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

    mode = "one-shot" if args.one_shot else ("loop" if args.loop else "auto")

    process_videos(
        video_paths=video_paths,
        output_dir=args.output,
        default_frames=args.frames,
        overrides=overrides,
        green_threshold=args.green_threshold,
        keep_watermark_corner=args.keep_watermark_corner,
        mode=mode,
        trim=args.trim,
        make_zip=not args.no_zip,
    )


if __name__ == "__main__":
    main()