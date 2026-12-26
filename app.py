# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "flask",
#   "pillow",
#   "numpy",
#   "scipy",
#   "scikit-image",
#   "scikit-learn",
#   "ovos-color-parser",
# ]
# ///
"""Simple bilingual (Turkish / English) Bootstrap web UI for fabric_color_reduce.

Run:
    uv run app.py
    HOST=0.0.0.0 PORT=8080 uv run app.py

Nothing is stored server-side: the uploaded photo and generated images exist
only for the POST request; results are returned inline as base64 data URIs.
"""
from __future__ import annotations

import base64
import io
import os

from flask import Flask, redirect, render_template, request, url_for
from PIL import Image
from werkzeug.middleware.proxy_fix import ProxyFix

from fabric_color_reduce import (
    SUPPORTED_LANGS,
    compute_reduction,
    hex_color,
    palette_image,
    pattern_image,
    reduced_image,
)

DEFAULT_FORM = {"grid_width": "48", "colors": ""}

STRINGS = {
    "tr": {
        "app_title": "Kumaş Renk Azaltma",
        "tagline": "Bir kumaş fotoğrafı yükleyin; küçük bir iplik paleti ve örgü deseni elde edin.",
        "photo_label": "Kumaş fotoğrafı",
        "photo_help": "PNG, JPEG veya WebP, en fazla 12 MB.",
        "take_photo": "Fotoğraf çek",
        "choose_photo": "Galeriden seç",
        "chosen_file": "Seçilen dosya:",
        "grid_label": "Yatay hücre sayısı",
        "colors_label": "Renk sayısı",
        "auto": "Otomatik",
        "colors_help": "Boş bırakırsanız otomatik bulunur. Kumaşın 4 rengi olduğunu biliyorsanız 4 yazın.",
        "submit": "Renkleri azalt",
        "submitting": "İşleniyor...",
        "result_title": "Sonuç",
        "new_image": "Yeni fotoğraf",
        "save_bmp": "BMP indir",
        "palette": "Palet",
        "colors_word": "renk",
        "download_png": "PNG indir",
        "pattern": "Desen",
        "cells": "hücre",
        "reduced_photo": "Azaltılmış fotoğraf",
        "download": "İndir",
        "another_photo": "Başka bir fotoğraf azalt",
        "language": "Dil",
        "lang_tr": "Türkçe",
        "lang_en": "English",
        "alt_pattern": "Azaltılmış renklerle örgü deseni",
        "alt_reduced": "Palet renklerine indirgenmiş kumaş fotoğrafı",
        "err_no_file": "Önce bir kumaş fotoğrafı seçin.",
        "err_grid": "Yatay hücre sayısı 8 ile 200 arasında bir tam sayı olmalıdır.",
        "err_colors": "Renk sayısı 2 ile 12 arasında bir tam sayı olmalıdır veya otomatik için boş bırakılmalıdır.",
        "err_image": "Bu dosya geçerli bir görsel değil. PNG, JPEG veya WebP yükleyin.",
        "err_process": "Bu görsel işlenemedi: {error}",
        "err_large": "Dosya 12 MB sınırını aşıyor.",
        "note_requested": "İstenen renk sayısı {requested}; bulunan farklı renk grubu {found}.",
    },
    "en": {
        "app_title": "Fabric Color Reduce",
        "tagline": "Upload a fabric photo. Get a small yarn palette and a stitch-color pattern grid.",
        "photo_label": "Fabric photo",
        "photo_help": "PNG, JPEG or WebP, up to 12 MB.",
        "take_photo": "Take photo",
        "choose_photo": "Choose photo",
        "chosen_file": "Selected file:",
        "grid_label": "Stitch cells across",
        "colors_label": "Colors",
        "auto": "Auto",
        "colors_help": "Leave empty for auto. Set 4 if you know the fabric has 4 colors.",
        "submit": "Reduce colors",
        "submitting": "Processing...",
        "result_title": "Result",
        "new_image": "New image",
        "save_bmp": "Save BMP",
        "palette": "Palette",
        "colors_word": "colors",
        "download_png": "Download PNG",
        "pattern": "Pattern",
        "cells": "cells",
        "reduced_photo": "Reduced photo",
        "download": "Download",
        "another_photo": "Reduce another photo",
        "language": "Language",
        "lang_tr": "Türkçe",
        "lang_en": "English",
        "alt_pattern": "Reduced-color stitch pattern grid",
        "alt_reduced": "Fabric photo reduced to the palette colors",
        "err_no_file": "Choose a fabric photo first.",
        "err_grid": "Stitch cells across must be a whole number between 8 and 200.",
        "err_colors": "Colors must be a whole number between 2 and 12, or left empty for auto.",
        "err_image": "That file is not a valid image. Upload a PNG, JPEG or WebP.",
        "err_process": "Could not process this image: {error}",
        "err_large": "File is larger than 12 MB.",
        "note_requested": "Requested {requested} colors, but only {found} distinct groups were found.",
    },
}

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def bmp_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="BMP")
    return buf.getvalue()


def data_uri(data: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def get_lang() -> str:
    lang = request.values.get("lang")
    if lang in SUPPORTED_LANGS:
        return lang
    return request.accept_languages.best_match(SUPPORTED_LANGS) or "tr"


def detail_text(entry: dict, lang: str) -> str:
    cov = f"{entry['coverage']:.1f}"
    pat = f"{entry['pattern_pct']:.1f}"
    if lang == "tr":
        return f"{entry['hex']} · kumaşın %{cov.replace('.', ',')}'i · hücrelerin %{pat.replace('.', ',')}'si"
    return f"{entry['hex']} · {cov}% of fabric · {pat}% of cells"


@app.get("/")
def index():
    lang = get_lang()
    return render_template(
        "index.html",
        t=STRINGS[lang],
        lang=lang,
        values=DEFAULT_FORM,
        switch_urls={code: url_for("index", lang=code) for code in SUPPORTED_LANGS},
    )


@app.post("/")
def upload():
    lang = get_lang()
    t = STRINGS[lang]
    values = {
        "grid_width": (request.form.get("grid_width") or "48").strip(),
        "colors": (request.form.get("colors") or "").strip(),
    }
    switch_urls = {code: url_for("index", lang=code) for code in SUPPORTED_LANGS}

    def fail(message: str):
        return render_template(
            "index.html",
            t=t,
            lang=lang,
            values=values,
            error=message,
            switch_urls=switch_urls,
        ), 400

    file = next((f for f in request.files.getlist("image") if f and f.filename), None)
    if file is None:
        return fail(t["err_no_file"])

    try:
        grid_width = int(values["grid_width"])
        if not 8 <= grid_width <= 200:
            raise ValueError
    except ValueError:
        return fail(t["err_grid"])

    colors = None
    if values["colors"]:
        try:
            colors = int(values["colors"])
            if not 2 <= colors <= 12:
                raise ValueError
        except ValueError:
            return fail(t["err_colors"])

    raw = file.read()
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            probe.verify()
    except Exception:
        return fail(t["err_image"])

    try:
        reduction = compute_reduction(io.BytesIO(raw), grid_width=grid_width, colors=colors)
        palette = reduction["palette"]
        grid = reduction["grid"]
        valid = max(1, grid["valid"])
        entries = [
            {
                "names": entry["names"],
                "hex": hex_color(entry["rgb"]),
                "coverage": round(entry["coverage"] * 100, 1),
                "pattern_pct": round(count / valid * 100, 1),
            }
            for entry, count in zip(palette, grid["counts"])
        ]
        reduced_img = reduced_image(reduction)
        reduced_uri = data_uri(png_bytes(reduced_img))
        bmp_uri = data_uri(bmp_bytes(reduced_img), "image/bmp")
        views = {}
        for code in SUPPORTED_LANGS:
            code_t = STRINGS[code]
            note = None
            if colors and len(entries) < colors:
                note = code_t["note_requested"].format(requested=colors, found=len(entries))
            views[code] = {
                "lang": code,
                "t": code_t,
                "title": f"{code_t['result_title']} · {code_t['app_title']}",
                "palette": [
                    {
                        "name": entry["names"][code],
                        "hex": entry["hex"],
                        "detail": detail_text(entry, code),
                    }
                    for entry in entries
                ],
                "grid_width": grid["width"],
                "grid_height": grid["height"],
                "note": note,
                "images": {
                    "palette.png": data_uri(png_bytes(palette_image(palette, code))),
                    "pattern.png": data_uri(png_bytes(pattern_image(reduction["grid_idx"], palette, code))),
                    "reduced.png": reduced_uri,
                },
                "new_url": url_for("index", lang=code),
            }
    except Exception as exc:
        return fail(t["err_process"].format(error=exc))

    return render_template("result.html", lang=lang, views=views, bmp_uri=bmp_uri)


@app.after_request
def no_store(response):
    if not request.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(413)
def too_large(_error):
    lang = get_lang()
    return render_template(
        "index.html",
        t=STRINGS[lang],
        lang=lang,
        values=DEFAULT_FORM,
        error=STRINGS[lang]["err_large"],
        switch_urls={code: url_for("index", lang=code) for code in SUPPORTED_LANGS},
    ), 413


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5050"))
    app.run(host=host, port=port, debug=False)
