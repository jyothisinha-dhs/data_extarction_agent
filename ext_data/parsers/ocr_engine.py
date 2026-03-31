"""
OCR engine for scanned PDFs – uses Tesseract via pytesseract.

Provides two entry points:
  - run_ocr(file_path)            → plain text
  - run_ocr_with_boxes(file_path) → (text, word_boxes)
"""

from __future__ import annotations

import os
import fitz  # PyMuPDF – for converting PDF pages to images
import numpy as np
import pytesseract
from PIL import Image, ImageFilter, ImageEnhance, ImageOps
from typing import TypedDict

from ext_data.config import (
    TESSERACT_CMD,
    OCR_LANG,
    OCR_DPI,
    OCR_RESIZE_MIN_WIDTH,
    OCR_DENOISE_STRENGTH,
    OCR_BINARIZE_BLOCK_SIZE,
    OCR_BINARIZE_C,
)

# Point Tesseract binary (Windows-specific default)
if os.path.isfile(TESSERACT_CMD):
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD


class WordBox(TypedDict):
    text: str
    x: int
    y: int
    w: int
    h: int


# ── Image preprocessing ───────────────────────────────────────

def _preprocess(img: Image.Image) -> Image.Image:
    """
    Clean up an image before OCR:
      1. Convert to grayscale
      2. Resize if too small
      3. Enhance contrast
      4. Denoise (median filter)
      5. Binarize (adaptive-style via global threshold)
    """
    # 1. Grayscale
    img = img.convert("L")

    # 2. Resize small images
    if img.width < OCR_RESIZE_MIN_WIDTH:
        scale = OCR_RESIZE_MIN_WIDTH / img.width
        img = img.resize(
            (int(img.width * scale), int(img.height * scale)),
            Image.LANCZOS,
        )

    # 3. Contrast enhancement
    img = ImageEnhance.Contrast(img).enhance(1.8)

    # 4. Denoise – median filter approximates cv2.fastNlMeansDenoising
    img = img.filter(ImageFilter.MedianFilter(size=3))

    # 5. Binarize – simple Otsu-like threshold using numpy
    arr = np.array(img)
    threshold = _otsu_threshold(arr)
    arr = ((arr > threshold) * 255).astype(np.uint8)
    img = Image.fromarray(arr)

    return img


def _otsu_threshold(gray: np.ndarray) -> int:
    """Compute Otsu's optimal threshold for a grayscale image array."""
    hist, _ = np.histogram(gray.ravel(), bins=256, range=(0, 256))
    total = gray.size
    current_sum = 0.0
    total_sum = float(np.dot(np.arange(256), hist))
    weight_bg = 0.0
    max_variance = 0.0
    best_thresh = 0

    for t in range(256):
        weight_bg += hist[t]
        if weight_bg == 0:
            continue
        weight_fg = total - weight_bg
        if weight_fg == 0:
            break
        current_sum += t * hist[t]
        mean_bg = current_sum / weight_bg
        mean_fg = (total_sum - current_sum) / weight_fg
        variance = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
        if variance > max_variance:
            max_variance = variance
            best_thresh = t

    return best_thresh


# ── PDF → images ──────────────────────────────────────────────

def _pdf_to_images(file_path: str, dpi: int = OCR_DPI) -> list[Image.Image]:
    """Render every page of a PDF to a PIL Image at the given DPI."""
    images: list[Image.Image] = []
    zoom = dpi / 72
    mat = fitz.Matrix(zoom, zoom)
    with fitz.open(file_path) as doc:
        for page in doc:
            pix = page.get_pixmap(matrix=mat)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            images.append(img)
    return images


# ── Public API ────────────────────────────────────────────────

def run_ocr(file_path: str) -> str:
    """
    Run OCR on every page of a PDF and return the combined text.
    """
    images = _pdf_to_images(file_path)
    text_parts: list[str] = []

    for img in images:
        processed = _preprocess(img)
        text = pytesseract.image_to_string(processed, lang=OCR_LANG)
        if text.strip():
            text_parts.append(text.strip())

    return "\n".join(text_parts)


def run_ocr_with_boxes(file_path: str) -> tuple[str, list[WordBox]]:
    """
    Run OCR and return (full_text, list_of_word_boxes).

    Each WordBox carries the word text plus its bounding rectangle
    (x, y, w, h) in pixel coordinates.  Multi-page PDFs accumulate
    a Y-offset so boxes from later pages don't overlap earlier ones.
    """
    images = _pdf_to_images(file_path)
    all_text_parts: list[str] = []
    all_boxes: list[WordBox] = []
    y_offset = 0

    for img in images:
        processed = _preprocess(img)

        # Full text
        text = pytesseract.image_to_string(processed, lang=OCR_LANG)
        if text.strip():
            all_text_parts.append(text.strip())

        # Word-level bounding boxes
        data = pytesseract.image_to_data(processed, lang=OCR_LANG, output_type=pytesseract.Output.DICT)
        n = len(data["text"])
        for i in range(n):
            word = data["text"][i].strip()
            if not word:
                continue
            all_boxes.append(
                WordBox(
                    text=word,
                    x=data["left"][i],
                    y=data["top"][i] + y_offset,
                    w=data["width"][i],
                    h=data["height"][i],
                )
            )

        y_offset += img.height

    full_text = "\n".join(all_text_parts)
    return full_text, all_boxes
