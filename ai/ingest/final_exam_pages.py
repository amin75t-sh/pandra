# ai/ingest/final_exam_pages.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Official final exam PDFs -> page images, and figure crops from them.

Every page goes through vision for STRUCTURE. Many PDFs also carry a text
layer whose letters are exact (vision rewrites rare words) but whose order and
spacing are unreliable; it rides along as `RenderedPage.text_layer` so the
prompt can use it for letters only. Scanned pages have none."""
import io
import logging
import os
import unicodedata
from dataclasses import dataclass

import pdfplumber
from PIL import Image

log = logging.getLogger(__name__)

# Fewer non-space characters than this = scan or watermark only, not a layer.
MIN_TEXT_LAYER_CHARS = 80


@dataclass
class RenderedPage:
    index: int            # 0-based page number inside its source PDF
    source: str           # "questions" | "key" | "combined"
    image: Image.Image
    text_layer: str = ""  # NFKC PDF text, "" when the page has no usable layer

    def png(self) -> bytes:
        buf = io.BytesIO()
        self.image.save(buf, format="PNG")
        return buf.getvalue()


def _raw_text_layers(path: str) -> list[str]:
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(path)
    try:
        return [pdf[i].get_textpage().get_text_range() for i in range(len(pdf))]
    finally:
        pdf.close()


def _clean_text_layer(raw: str) -> str:
    text = unicodedata.normalize("NFKC", raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    return text if len("".join(text.split())) >= MIN_TEXT_LAYER_CHARS else ""


def _text_layers(path: str, count: int) -> list[str]:
    try:
        raws = _raw_text_layers(path)
    except Exception as e:  # a bad text layer must never block rendering
        log.warning("text layer unavailable for %s (%s)", path, e)
        return [""] * count
    out = []
    for i in range(count):
        try:
            out.append(_clean_text_layer(raws[i]))
        except Exception:
            out.append("")
    return out


def render_pdf(path: str, source: str, resolution: int = 150) -> list[RenderedPage]:
    with pdfplumber.open(path) as pdf:
        layers = _text_layers(path, len(pdf.pages))
        return [RenderedPage(i, source, page.to_image(resolution=resolution).original.convert("RGB"),
                             layers[i])
                for i, page in enumerate(pdf.pages)]


def crop_figure(page: RenderedPage, bbox, out_path: str) -> None:
    """`bbox` is [x0, y0, x1, y1] as fractions of the page, top-left origin —
    the shape the vision prompt asks for. A small margin keeps edge strokes."""
    x0, y0, x1, y1 = (min(max(float(v), 0.0), 1.0) for v in bbox)
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"empty figure box {list(bbox)}")
    w, h = page.image.size
    pad = 0.01
    box = (int(max(x0 - pad, 0) * w), int(max(y0 - pad, 0) * h),
           int(min(x1 + pad, 1) * w), int(min(y1 + pad, 1) * h))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    page.image.crop(box).save(out_path, format="PNG")
