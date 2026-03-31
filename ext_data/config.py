"""
Central configuration for the invoice extraction pipeline.
"""

import os

# ── File handling ──────────────────────────────────────────────
SUPPORTED_EXTENSIONS = {".pdf", ".docx"}
MAX_FILE_SIZE_MB = 50

# ── OCR settings ──────────────────────────────────────────────
TESSERACT_CMD = os.getenv("TESSERACT_CMD", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
OCR_LANG = "eng"
OCR_DPI = 300
OCR_MIN_TEXT_LENGTH = 50  # below this, consider the PDF scanned

# ── OCR preprocessing ─────────────────────────────────────────
OCR_RESIZE_MIN_WIDTH = 1000
OCR_DENOISE_STRENGTH = 10
OCR_BINARIZE_BLOCK_SIZE = 31
OCR_BINARIZE_C = 10

# ── NLP models ────────────────────────────────────────────────
SPACY_MODEL = "en_core_web_sm"
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
NUEXTRACT_MODEL = "nuextract:3.8b"

# ── Extraction thresholds ─────────────────────────────────────
LINE_ITEM_ROW_Y_TOLERANCE = 8   # pixels – words within this Y-range → same row
LINE_ITEM_COL_X_GAP = 40        # pixels – gap that separates columns
VENDOR_NAME_MAX_LINES = 5       # how many top lines to scan for vendor name

# ── Block-level layout extraction ────────────────────────────
LAYOUT_ROW_Y_TOLERANCE = 6.0    # points – blocks within this Y gap → same visual row
LAYOUT_COLUMN_GAP_RATIO = 0.20  # fraction of page width that separates L/R columns
LAYOUT_MIN_BLOCKS = 5           # minimum blocks to consider PDF as having layout data
