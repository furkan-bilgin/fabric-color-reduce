# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "scipy", "scikit-image", "scikit-learn", "ovos-color-parser"]
# ///
"""Reduce a fabric photo to a yarn-colour palette and a stitch pattern grid.

Usage:
    uv run fabric_color_reduce.py fabric.png [--out DIR] [--grid-width 48] [--colors N] [--lang tr|en]

Outputs (in DIR, default: <image dir>/<image stem>-reduced/):
    palette.png   swatches with Turkish/English colour names (ovos-color-parser), hex, coverage
    pattern.png   colour-reduced stitch grid with legend
    reduced.png   photo posterised to the palette colours
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import numpy as np
from ovos_color_parser import lookup_name, sRGBAColor
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import uniform_filter
from skimage import color, filters, morphology
from sklearn.cluster import KMeans

MAX_SIDE = 700
SUPPORTED_LANGS = ("tr", "en")


def load_image(source) -> tuple[Image.Image, np.ndarray, np.ndarray]:
    img = Image.open(source).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    rgb = np.asarray(img, dtype=np.float64) / 255.0
    lab = color.rgb2lab(rgb)
    return img, rgb, lab


def fabric_mask(lab: np.ndarray) -> np.ndarray:
    """Keep textured fabric regions, drop smooth background."""
    lum = lab[..., 0]
    mean = uniform_filter(lum, size=7)
    std = np.sqrt(np.maximum(uniform_filter(lum * lum, size=7) - mean * mean, 0))
    tex = std > max(1.5, filters.threshold_otsu(std))
    tex = morphology.closing(tex, morphology.disk(6))
    tex = morphology.opening(tex, morphology.disk(3))
    tex = morphology.remove_small_objects(tex, max_size=int(0.03 * tex.size))
    tex = morphology.remove_small_holes(tex, max_size=int(0.002 * tex.size))
    return tex if tex.mean() >= 0.2 else np.ones_like(tex)


def color_name(rgb: tuple[int, int, int], lang: str = "tr") -> str:
    """Localized colour name from ovos-color-parser's wordlist (tr or en)."""
    c = sRGBAColor(int(rgb[0]), int(rgb[1]), int(rgb[2]))
    return lookup_name(c, lang=lang, namespace="colors", nearest=True)


def extract_palette(
    lab: np.ndarray, rgb: np.ndarray, mask: np.ndarray, colors: int | None = None
) -> list[dict]:
    """Cluster fabric pixels and group them into yarn colours.

    Chroma is boosted in the clustering feature space so small saturated yarn
    areas (stripes) are not swallowed by large shaded neutral areas (knit folds).
    Grouped chromatic clusters stay separate, so any number of yarn colours works.
    """
    flat = lab[mask]
    flat_rgb = rgb[mask] * 255
    n_pix = len(flat)
    k = min(max(12, (colors or 3) * 3), max(4, n_pix // 100))
    feat = np.column_stack([flat[:, 0], flat[:, 1] * 2.5, flat[:, 2] * 2.5])
    km = KMeans(n_clusters=k, n_init=5, random_state=0).fit(feat)

    clusters = []
    for i in range(k):
        sel = km.labels_ == i
        if not sel.any():
            continue
        l, a, b = flat[sel].mean(axis=0)
        clusters.append(
            {"sel": sel, "L": l, "a": a, "b": b, "C": math.hypot(a, b), "n": int(sel.sum())}
        )

    chromatic, tinted, dark, light = [], [], [], []
    for c in clusters:
        if c["C"] >= 10:
            chromatic.append(c)
        elif c["a"] >= 3.5 and c["L"] >= 45:
            tinted.append(c)  # low-chroma light pink / warm white
        elif c["L"] < 60:
            dark.append(c)
        else:
            light.append(c)

    # Bright highlights of a light-pink yarn belong to the tinted group.
    if tinted:
        stay = []
        for c in light:
            (tinted if c["a"] >= 2.0 else stay).append(c)
        light = stay
        # Pale-pink chromatic clusters are shading of the same light-pink yarn.
        t_n = sum(c["n"] for c in tinted)
        t_center = np.array(
            [sum(c["L"] * c["n"] for c in tinted) / t_n,
             sum(c["a"] * c["n"] for c in tinted) / t_n,
             sum(c["b"] * c["n"] for c in tinted) / t_n]
        )
        stay_chrom = []
        for c in chromatic:
            cc = np.array([[c["L"], c["a"], c["b"]]])
            close = float(color.deltaE_ciede2000(t_center[None, :], cc)[0])
            if c["a"] >= 3 and c["L"] >= 55 and c["C"] < 15 and close < 15:
                tinted.append(c)
            else:
                stay_chrom.append(c)
        chromatic = stay_chrom

    def merge_similar(pool: list[dict], threshold: float = 12.0) -> list[list[dict]]:
        out: list[dict] = []
        for c in sorted(pool, key=lambda x: -x["n"]):
            placed = False
            for g in out:
                if float(color.deltaE_ciede2000(g["center"][None, :], np.array([[c["L"], c["a"], c["b"]]]))[0]) < threshold:
                    g["members"].append(c)
                    n = sum(m["n"] for m in g["members"])
                    g["center"] = np.array(
                        [sum(m["L"] * m["n"] for m in g["members"]) / n,
                         sum(m["a"] * m["n"] for m in g["members"]) / n,
                         sum(m["b"] * m["n"] for m in g["members"]) / n]
                    )
                    placed = True
                    break
            if not placed:
                out.append({"members": [c], "center": np.array([c["L"], c["a"], c["b"]])})
        return [g["members"] for g in out]

    def finalize(kind: str, members: list[dict]) -> dict:
        sel = np.zeros(n_pix, bool)
        for m in members:
            sel |= m["sel"]
        idx = np.where(sel)[0]
        vals = flat[idx]
        if kind == "dark":
            keep = vals[:, 0] <= np.percentile(vals[:, 0], 30)
        elif kind == "tinted":
            keep = vals[:, 0] >= np.percentile(vals[:, 0], 50)
        elif kind == "chrom":
            ch = np.hypot(vals[:, 1], vals[:, 2])
            keep = ch >= np.percentile(ch, 50)
        else:
            keep = np.ones(len(vals), bool)
        med_lab = np.median(vals[keep], axis=0)
        med_rgb = tuple(int(round(v)) for v in np.median(flat_rgb[idx][keep], axis=0))
        return {
            "kind": kind,
            "members": members,
            "lab": med_lab,
            "rgb": med_rgb,
            "coverage": len(idx) / n_pix,
            "names": {lang: color_name(med_rgb, lang) for lang in SUPPORTED_LANGS},
        }

    entries: list[dict] = []
    for kind, members in (("dark", dark), ("tinted", tinted), ("light", light)):
        if members:
            entries.append(finalize(kind, members))
    for members in merge_similar(chromatic):
        entries.append(finalize("chrom", members))

    def merge_entries(entries: list[dict], i: int, j: int) -> list[dict]:
        keep = entries[i] if entries[i]["coverage"] >= entries[j]["coverage"] else entries[j]
        members = entries[i]["members"] + entries[j]["members"]
        merged = finalize(keep["kind"], members)
        return [e for k, e in enumerate(entries) if k not in (i, j)] + [merged]

    if colors is None:
        # Fold tiny shading/edge fragments into the nearest real yarn colour.
        while len(entries) > 2:
            small = [i for i, e in enumerate(entries) if e["coverage"] < 0.025]
            if not small:
                break
            i = min(small, key=lambda j: entries[j]["coverage"])
            j = min(
                (k for k in range(len(entries)) if k != i),
                key=lambda k: float(color.deltaE_ciede2000(entries[i]["lab"][None, :], entries[k]["lab"][None, :])[0]),
            )
            entries = merge_entries(entries, i, j)
    else:
        while len(entries) > colors:
            pairs = [
                (float(color.deltaE_ciede2000(a["lab"][None, :], b["lab"][None, :])[0]), i, j)
                for i, a in enumerate(entries)
                for j, b in enumerate(entries)
                if i < j
            ]
            _, i, j = min(pairs)
            entries = merge_entries(entries, i, j)

    entries.sort(key=lambda e: -e["coverage"])
    total = sum(e["coverage"] for e in entries)
    for e in entries:
        e["coverage"] /= total
    return entries


def hex_color(rgb: tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % rgb


def load_font(size: int) -> ImageFont.ImageFont:
    for p in (
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                pass
    return ImageFont.load_default()


def label_rgb(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    l = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]
    return (25, 25, 25) if l > 140 else (245, 245, 245)


def palette_image(palette: list[dict], lang: str = "tr") -> Image.Image:
    w, row_h, pad = 820, 78, 18
    title_h = 56
    h = title_h + row_h * len(palette) + pad
    im = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(im)
    title = "İplik paleti" if lang == "tr" else "Yarn palette"
    d.text((pad, 14), title, fill=(20, 20, 20), font=load_font(28))
    f_name, f_meta = load_font(21), load_font(18)
    for i, e in enumerate(palette):
        y = title_h + i * row_h
        d.rounded_rectangle((pad, y, pad + 210, y + row_h - 12), radius=6, fill=e["rgb"])
        fg = label_rgb(e["rgb"])
        d.text((pad + 14, y + 12), e["names"][lang], fill=fg, font=f_name)
        d.text(
            (pad + 230, y + 8),
            f"{hex_color(e['rgb'])}   {e['coverage'] * 100:.1f}%",
            fill=(40, 40, 40),
            font=f_meta,
        )
        d.text(
            (pad + 230, y + 34),
            f"L*a*b* = {e['lab'][0]:.0f}, {e['lab'][1]:.0f}, {e['lab'][2]:.0f}",
            fill=(110, 110, 110),
            font=f_meta,
        )
    return im


def map_pixels(lab_flat: np.ndarray, palette_lab: np.ndarray) -> np.ndarray:
    """Index of nearest palette colour for each Lab pixel (CIEDE2000)."""
    d = color.deltaE_ciede2000(lab_flat[:, None, :], palette_lab[None, :, :])
    return np.argmin(d, axis=1)


def pattern_image(grid_idx: np.ndarray, palette: list[dict], lang: str = "tr") -> Image.Image:
    rows, cols = grid_idx.shape
    cell = max(6, min(16, 720 // cols))
    legend_h = 26 + 38 * len(palette) + 12
    margin = 16
    width = margin * 2 + cols * cell
    height = margin * 2 + rows * cell + legend_h
    im = Image.new("RGB", (max(width, 620), height), (250, 250, 250))
    d = ImageDraw.Draw(im)
    f_name, f_small = load_font(20), load_font(15)
    for r in range(rows):
        for c in range(cols):
            x0, y0 = margin + c * cell, margin + r * cell
            k = int(grid_idx[r, c])
            if k < 0:
                # no-stitch cell (background)
                d.rectangle((x0, y0, x0 + cell, y0 + cell), fill=(255, 255, 255))
                d.line((x0, y0, x0 + cell, y0 + cell), fill=(225, 225, 225))
            else:
                d.rectangle((x0, y0, x0 + cell, y0 + cell), fill=palette[k]["rgb"], outline=(228, 228, 228))
    y = margin * 2 + rows * cell + 10
    for e in palette:
        d.rectangle((margin, y + 2, margin + 44, y + 32), fill=e["rgb"], outline=(200, 200, 200))
        d.text((margin + 56, y + 4), f"{e['names'][lang]}  {hex_color(e['rgb'])}  {e['coverage'] * 100:.1f}%", fill=(35, 35, 35), font=f_name)
        y += 36
    if lang == "tr":
        caption = f"{cols} x {rows} hücre; bir hücre = bir iplik rengi; beyaz = örgü yok (arka plan)"
    else:
        caption = f"{cols} x {rows} cells; one cell = one yarn colour; white = no stitch (background)"
    d.text((margin, height - 26), caption, fill=(120, 120, 120), font=f_small)
    return im


def compute_reduction(
    source: str | Path, grid_width: int = 48, colors: int | None = None
) -> dict:
    """Extract the palette and stitch grid without writing files."""
    img, rgb, lab = load_image(source)
    mask = fabric_mask(lab)
    palette = extract_palette(lab, rgb, mask, colors=colors)
    if not palette:
        raise ValueError("No fabric colours found in this image.")

    palette_lab = np.array([e["lab"] for e in palette], dtype=np.float64)
    palette_rgb = np.array([e["rgb"] for e in palette], dtype=np.uint8)

    # Posterised full photo indices
    photo_idx = map_pixels(lab.reshape(-1, 3), palette_lab).reshape(lab.shape[:2])

    # Stitch grid: average each cell, then assign its single palette colour
    grid_w = max(8, grid_width)
    grid_h = max(8, round(grid_w * img.height / img.width))
    grid_img = img.resize((grid_w, grid_h), Image.Resampling.BOX)
    grid_lab = color.rgb2lab(np.asarray(grid_img, dtype=np.float64) / 255.0).reshape(-1, 3)
    grid_idx = map_pixels(grid_lab, palette_lab).reshape(grid_h, grid_w)
    grid_mask = np.asarray(
        Image.fromarray((mask * 255).astype(np.uint8)).resize((grid_w, grid_h), Image.Resampling.BOX)
    ) / 255.0
    if (grid_mask >= 0.5).mean() >= 0.3:
        grid_idx = np.where(grid_mask >= 0.5, grid_idx, -1)

    valid = grid_idx[grid_idx >= 0]
    counts = [int(v) for v in np.bincount(valid, minlength=len(palette))]
    return {
        "palette": palette,
        "palette_rgb": palette_rgb,
        "photo_idx": photo_idx,
        "grid_idx": grid_idx,
        "grid": {"width": grid_w, "height": grid_h, "counts": counts, "valid": int(len(valid))},
    }


def reduced_image(reduction: dict) -> Image.Image:
    return Image.fromarray(reduction["palette_rgb"][reduction["photo_idx"]], "RGB")


def render_assets(reduction: dict, out_dir: str | Path, lang: str = "tr") -> None:
    """Write reduced.png, palette.png and pattern.png for one language."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    palette = reduction["palette"]
    reduced_image(reduction).save(out_dir / "reduced.png")
    palette_image(palette, lang).save(out_dir / "palette.png")
    pattern_image(reduction["grid_idx"], palette, lang).save(out_dir / "pattern.png")


def process_image(
    source: str | Path,
    out_dir: str | Path,
    grid_width: int = 48,
    colors: int | None = None,
    lang: str = "tr",
) -> dict:
    """Run the full palette + pattern pipeline and write the three PNGs."""
    reduction = compute_reduction(source, grid_width, colors)
    render_assets(reduction, out_dir, lang)
    palette = reduction["palette"]
    note = None
    if colors and len(palette) < colors:
        note = f"Requested {colors} colours, but only {len(palette)} distinct groups were found."
    return {
        "palette": palette,
        "grid": reduction["grid"],
        "note": note,
        "out_dir": Path(out_dir),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--grid-width", type=int, default=48, help="stitch cells across (default 48)")
    ap.add_argument("--colors", type=int, default=None, help="expected yarn colour count (default: auto)")
    ap.add_argument("--lang", choices=SUPPORTED_LANGS, default="tr", help="colour name language (default: tr)")
    args = ap.parse_args()

    out_dir = args.out or args.image.with_name(args.image.stem + "-reduced")
    result = process_image(args.image, out_dir, grid_width=args.grid_width, colors=args.colors, lang=args.lang)
    palette, grid = result["palette"], result["grid"]
    if result["note"]:
        print(f"Note: {result['note']}")

    print(f"Palette ({len(palette)} colours):")
    for e in palette:
        print(f"  {e['names'][args.lang]:<16} {hex_color(e['rgb'])}  {e['coverage'] * 100:5.1f}%")
    print(f"\nPattern: {grid['width']} x {grid['height']} cells")
    total = max(1, grid["valid"])
    for e, n in zip(palette, grid["counts"]):
        print(f"  {e['names'][args.lang]:<16} {n / total * 100:5.1f}% of stitches")
    print(f"\nWrote: {out_dir / 'palette.png'}\n       {out_dir / 'pattern.png'}\n       {out_dir / 'reduced.png'}")


if __name__ == "__main__":
    main()
