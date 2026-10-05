# ai/ingest/final_exam_pages.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Official final exam PDFs -> page images, and figure crops from them.

Every page goes through vision: the question PDFs carry a text layer but its
Persian is reversed and shuffled, and the correction guides are pure scans
(see the spec's «منبع داده» section)."""
import io
import os
from dataclasses import dataclass

import pdfplumber
from PIL import Image


@dataclass
class RenderedPage:
    index: int            # 0-based page number inside its source PDF
    source: str           # "questions" | "key" | "combined"
    image: Image.Image

    def png(self) -> bytes:
        buf = io.BytesIO()
        self.image.save(buf, format="PNG")
        return buf.getvalue()


def render_pdf(path: str, source: str, resolution: int = 150) -> list[RenderedPage]:
    with pdfplumber.open(path) as pdf:
        return [RenderedPage(i, source, page.to_image(resolution=resolution).original.convert("RGB"))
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
