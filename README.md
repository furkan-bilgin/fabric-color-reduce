# fabric-color-reduce

Turn a close-up fabric photo into a yarn palette and a stitch-colour pattern grid.

Runs locally with open-source libraries only. No accounts, no cloud, no fees.

## Web UI

A simple bilingual (Turkish / English) Bootstrap 5 interface wraps the same pipeline.

```bash
uv run app.py
# open http://127.0.0.1:5050
```

- Turkish / English language switch on every page. Default language follows the browser (`Accept-Language`); `?lang=tr` and `?lang=en` override it.
- Add a photo from the gallery/files or take one directly on a phone (`capture="environment"`).
- Submit button shows a spinner while processing.
- Result page shows the palette (name, hex, coverage, cell share), the pattern grid, the reduced photo, and download buttons. The top **Save BMP** button downloads the reduced photo as an uncompressed `.bmp` file.
- Mobile friendly; Bootstrap CSS is vendored in `static/` so it works offline.
- Nothing is persisted: no uploaded photo and no generated image is written to disk or kept in server memory. The result HTML embeds both language variants as base64 data URIs, so language switching works without a server round-trip. Responses send `Cache-Control: no-store`.
- Default port is 5050. Set `HOST` / `PORT` to change:

```bash
HOST=0.0.0.0 PORT=8080 uv run app.py
```

`HOST=0.0.0.0` makes it reachable from a phone on the same network (`http://<server-ip>:5050`).

Behind a reverse proxy at a subpath, pass the prefix with `X-Forwarded-Prefix` (the app uses Werkzeug `ProxyFix`):

```nginx
location /fabric-color-reduce/ {
    proxy_pass http://127.0.0.1:5050/;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Prefix /fabric-color-reduce;
    client_max_body_size 12m;
}
```

## Quick start

```bash
uv run fabric_color_reduce.py fabric.png
```

`uv` reads the inline dependency block and installs Pillow, NumPy, SciPy, scikit-image, scikit-learn and ovos-color-parser automatically.

Options:

```
uv run fabric_color_reduce.py fabric.png --out out/ --grid-width 48 --colors 4 --lang en
```

- `--grid-width`: number of stitch cells across. Use your real repeat/stitch count when you know it. Default 48.
- `--colors`: expected yarn colour count. Default is auto. Use it when you know the fabric has 4 (or N) colours, or when a colour covers less than 2.5% of the photo.
- `--lang`: `tr` (default) or `en` for colour names and text inside the output PNGs.
- `--out`: output folder. Default is `<image-name>-reduced/` next to the image.

## Output files

| File | Contents |
|---|---|
| `palette.png` | Swatches with localized (Turkish/English) colour names, hex values, coverage |
| `pattern.png` | Stitch grid, one palette colour per cell; white hatched cells = background (no stitch) |
| `reduced.png` | Whole photo posterised to the palette colours |

## How the palette is found

1. **Fabric mask**: local lightness variation (7 px local std) finds textured fabric; Otsu threshold, morphology, small-object removal and hole filling drop smooth wall/floor background.
2. **Over-segment**: convert pixels to CIELAB and run k-means (K=12 by default) with boosted chroma (`L, 2.5a, 2.5b`), so small saturated stripes are not swallowed by large shaded neutral areas.
3. **Group clusters into yarn colours**:
   - `C >= 10`: chromatic yarn clusters. Each hue stays its own group; close clusters (CIEDE2000 < 12) merge as shading of the same yarn. This lets multi-colour fabrics work.
   - `C < 10`, `a >= 3.5`, `L >= 45`: light pink-tinted yarn (pale pink / warm white).
   - `C < 10`, `L < 60`: neutral dark yarn (black / charcoal).
   - rest: neutral light yarn (white / grey).
   - Bright pink-tinted light clusters and pale-pink chromatic clusters fold into the tinted group.
4. **Representative colour**: core pixels, not a flat average. Neutral dark uses the darkest 30% of its group, chromatic uses the top 50% by chroma, tinted uses the brightest 50%; median Lab/RGB becomes the swatch.
5. **Count control**: auto mode merges groups under 2.5% coverage into the nearest colour. With `--colors N`, the closest pairs by CIEDE2000 merge until N remain (if fewer distinct groups exist, it returns what it found and prints a note).
6. **Naming**: `ovos-color-parser` (`lookup_name(..., lang="tr"` or `"en"`, `namespace="colors"`, `nearest=True`), an Apache-2.0 multilingual colour library. No hand-written naming rules.
7. **Pattern**: downsample the photo to the stitch grid, average each cell, map it to the nearest palette colour with CIEDE2000, and hide background cells.

## Limits

- The photo lighting changes the measured hex values. Use even, diffuse light and a grey card for repeatable results.
- `--grid-width` is a user setting, not a detected stitch count. For real production charts, set it from your weave/knit repeat and verify the grid against the fabric.
- `ovos-color-parser` ships a 50-name Turkish wordlist. Names are real Turkish words but coarse; use the hex values when you need precision.
- Auto mode needs each yarn colour to cover at least 2.5% of the fabric pixels. For small accent colours or an exact count, pass `--colors N`.
- Confetti cleanup, repeat detection, BOM/yarn-weight output and machine formats are not included yet.

## Related open-source projects

- **ovos-color-parser** (Apache-2.0) — multilingual colour naming and parsing: https://github.com/OpenVoiceOS/ovos-color-parser
- **KnitPlot** (MIT) — browser colourwork chart maker with image import, palette reduction, knitted preview, PDF/PNG export: https://github.com/syalr2/knitplot
- **FOSSASIA KnitWeb** — older web app that pixelates an image and maps cells to yarn colours: https://github.com/fossasia/knitweb
- **AYAB** — open-source knitting-machine control; needs an already indexed-colour PNG: https://github.com/AllYarnsAreBeautiful/ayab-desktop
- **AdaCAD** — weave-draft design, not photo palette reduction: https://github.com/UnstableDesign/AdaCAD

## License

MIT
