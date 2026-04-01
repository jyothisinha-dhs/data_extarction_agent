
from __future__ import annotations

import argparse
import glob
import logging
import os
import sys

from ext_data.agent.agent_controller import AgentController
from ext_data.output.json_writer import JSONWriter
from ext_data.output.result_mapper import map_invoice, map_line_items

_SUPPORTED_EXTENSIONS = {".pdf", ".docx"}


def _setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%H:%M:%S",
    )


def _process_file(
    file_path: str,
    controller: AgentController,
    output_dir: str,
    logger: logging.Logger,
) -> None:


    logger.info("Processing: %s", file_path)

    try:
        result = controller.process(file_path)
    except Exception as exc:
        logger.error("Failed to process %s: %s", file_path, exc)
        return

    # ── Map to output schemas ─────────────────────────────────
    invoice_data = map_invoice(result)
    line_items_data = map_line_items(result)

    # ── Write two output files ────────────────────────────────
    base = os.path.splitext(os.path.basename(file_path))[0]

    invoice_path = os.path.join(output_dir, f"{base}_invoice.json")
    items_path = os.path.join(output_dir, f"{base}_line_items.json")

    JSONWriter.to_file(invoice_data, invoice_path)
    JSONWriter.to_file(line_items_data, items_path)

    logger.info("Done. Invoice: %s", invoice_path)
    logger.info("Done. Line items: %s", items_path)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract structured data from invoice documents (PDF / DOCX)."
    )
    parser.add_argument(
        "path",
        help="Path to an invoice file or a folder containing invoice files.",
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

    input_path = os.path.abspath(args.path)
    output_dir = args.output_dir or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "output",
    )
    os.makedirs(output_dir, exist_ok=True)

    # ── Collect files to process ───────────────────────────────
    if os.path.isfile(input_path):
        files = [input_path]
    elif os.path.isdir(input_path):
        files = sorted(
            f for f in glob.glob(os.path.join(input_path, "*"))
            if os.path.isfile(f)
            and os.path.splitext(f)[1].lower() in _SUPPORTED_EXTENSIONS
        )
        if not files:
            logger.error("No supported files (PDF/DOCX) found in: %s", input_path)
            sys.exit(1)
        logger.info("Found %d file(s) in %s", len(files), input_path)
    else:
        logger.error("Path not found: %s", input_path)
        sys.exit(1)

    # ── Process ────────────────────────────────────────────────
    controller = AgentController()
    success = 0
    failed = 0

    for file_path in files:
        ext = os.path.splitext(file_path)[1].lower()
        if ext not in _SUPPORTED_EXTENSIONS:
            logger.warning("Skipping unsupported file: %s", file_path)
            continue
        try:
            _process_file(file_path, controller, output_dir, logger)
            success += 1
        except Exception as exc:
            logger.error("Error processing %s: %s", file_path, exc)
            failed += 1

    if len(files) > 1:
        logger.info("Completed: %d succeeded, %d failed out of %d files.",
                     success, failed, len(files))


if __name__ == "__main__":
    main()
