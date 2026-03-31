"""
Invoice Data Extraction – CLI entry point.

Usage:
    python -m ext_data.main <invoice_file> [--output-dir <dir>]
    python -m ext_data.main "PERRY INV148769 for PO526689.pdf"

Produces two output files per invoice:
    <invoice_name>_invoice.json      – invoice-level fields
    <invoice_name>_line_items.json   – line-item-level fields
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from ext_data.agent.agent_controller import AgentController
from ext_data.output.json_writer import JSONWriter
from ext_data.output.result_mapper import map_invoice, map_line_items


def _setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%H:%M:%S",
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract structured data from invoice documents (PDF / DOCX)."
    )
    parser.add_argument(
        "file",
        help="Path to the invoice file (PDF or DOCX).",
    )
    parser.add_argument(
        "--output-dir", "-o",
        default=None,
        help="Directory for output files.  Defaults to ./output/.",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable debug logging.",
    )
    args = parser.parse_args()

    _setup_logging(args.verbose)
    logger = logging.getLogger("ext_data.main")

    file_path = os.path.abspath(args.file)
    if not os.path.isfile(file_path):
        logger.error("File not found: %s", file_path)
        sys.exit(1)

    logger.info("Processing: %s", file_path)

    # ── Run pipeline ──────────────────────────────────────────
    controller = AgentController()
    result = controller.process(file_path)

    # ── Map to output schemas ─────────────────────────────────
    invoice_data = map_invoice(result)
    line_items_data = map_line_items(result)

    # ── Write two output files ────────────────────────────────
    base = os.path.splitext(os.path.basename(file_path))[0]
    output_dir = args.output_dir or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "output",
    )

    invoice_path = os.path.join(output_dir, f"{base}_invoice.json")
    items_path = os.path.join(output_dir, f"{base}_line_items.json")

    JSONWriter.to_file(invoice_data, invoice_path)
    JSONWriter.to_file(line_items_data, items_path)

    logger.info("Done. Invoice: %s", invoice_path)
    logger.info("Done. Line items: %s", items_path)


if __name__ == "__main__":
    main()
