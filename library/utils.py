"""Barcode / QR-code generation helpers.

Every physical copy gets a Code128 barcode (for scanning at the counter)
and every member gets a QR code on their card (for self-service check-in).
"""

from pathlib import Path

import barcode
import qrcode
from barcode.writer import ImageWriter
from flask import current_app


def _generated_dir() -> Path:
    directory = Path(current_app.config["GENERATED_DIR"])
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _slug(value: str) -> str:
    """Filesystem-safe version of a barcode / QR payload (Windows-hostile chars)."""
    keep = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in value)
    return keep.strip("_") or "file"


def _rel_url(path: Path) -> str:
    """Return the URL path for a file stored under library/static/."""
    static_root = Path(current_app.root_path) / "static"
    return "/static/" + path.relative_to(static_root).as_posix()


def make_barcode(value: str, prefix: str = "copy") -> str:
    """Generate a Code128 barcode PNG, return its /static/... URL."""
    directory = _generated_dir() / "barcodes"
    directory.mkdir(parents=True, exist_ok=True)
    code = barcode.get("code128", value, writer=ImageWriter())
    path = directory / f"{prefix}_{_slug(value)}.png"
    code.write(str(path), options={"module_height": 12, "font_size": 10})
    return _rel_url(path)


def make_qr(value: str, prefix: str = "qr") -> str:
    """Generate a QR code PNG, return its /static/... URL."""
    directory = _generated_dir() / "qr"
    directory.mkdir(parents=True, exist_ok=True)
    image = qrcode.make(value)
    path = directory / f"{prefix}_{_slug(value)}.png"
    image.save(path)
    return _rel_url(path)
