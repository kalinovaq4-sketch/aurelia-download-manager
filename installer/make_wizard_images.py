# MIT License
#
# Copyright (c) 2025 AditSoft Technologies Ltd.
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Render the Inno Setup wizard bitmaps from the application's own brand assets.

Inno Setup ships a plain white wizard banner. Generating ours from
``download-manager.svg`` keeps the installer chrome consistent with the app
icon, and avoids checking binary artwork into the repository that can drift
from the source SVG.

Usage::

    python -m installer.make_wizard_images <output-directory>
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# QPainter's text rendering resolves fonts through the platform font database,
# which only exists once a QGuiApplication is constructed. The build agent has
# no display, so fall back to Qt's offscreen platform unless the caller chose one.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPolygonF,
)

# Inno Setup's expected wizard banner geometry.
WIZARD_SIZE = (164, 314)
SMALL_SIZE = (55, 55)

# Matches the Deep Midnight Navy + 3uTools Azure Blue brand identity.
BACKGROUND_TOP = QColor("#0B1220")
BACKGROUND_BOTTOM = QColor("#02569B")
ACCENT_TOP = QColor("#38BDF8")
ACCENT_BOTTOM = QColor("#0088FF")
FOREGROUND = QColor("#FFFFFF")
HEADER_BACKGROUND = QColor("#FFFFFF")

ROOT = Path(__file__).resolve().parents[1]
ICON_SVG = ROOT / "download_manager" / "assets" / "download-manager.svg"


def _load_logo(size: int) -> QImage:
    """Rasterize the application icon at *size* pixels square.

    ``QImage`` rather than ``QPixmap`` on purpose: a pixmap needs a live
    ``QGuiApplication``, and this script has to run headless during the build.
    """
    logo = QImage(str(ICON_SVG))
    if logo.isNull():
        raise RuntimeError(
            f"could not load {ICON_SVG}; PySide6 must be installed with Qt SVG support"
        )
    return logo.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def _paint_background(painter: QPainter, width: int, height: int) -> None:
    gradient = QLinearGradient(QPointF(0, 0), QPointF(0, height))
    gradient.setColorAt(0.0, BACKGROUND_TOP)
    gradient.setColorAt(1.0, BACKGROUND_BOTTOM)
    painter.fillRect(0, 0, width, height, QBrush(gradient))


def _paint_wordmark(painter: QPainter, width: int, y: int, size: int) -> None:
    """Draw 'AURELIA • v1.0.0' letter-spaced beneath the logo."""
    font = QFont(painter.font())
    font.setPixelSize(size)
    font.setBold(True)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, size * 0.12)
    painter.setFont(font)
    painter.setPen(FOREGROUND)
    painter.drawText(
        QRectF(0, y, width, size * 1.4),
        Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
        "AURELIA • v1.0.0",
    )


def _paint_emblem(
    painter: QPainter,
    center_x: float,
    center_y: float,
    size: float,
    badge_top: QColor,
    badge_bottom: QColor,
) -> None:
    """Draw an Azure rounded badge with a white download-arrow glyph."""
    half = size / 2.0
    gradient = QLinearGradient(
        QPointF(center_x - half, center_y - half), QPointF(center_x + half, center_y + half)
    )
    gradient.setColorAt(0.0, badge_bottom)
    gradient.setColorAt(1.0, badge_top)
    painter.setBrush(QBrush(gradient))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(
        QRectF(center_x - half, center_y - half, size, size), size * 0.22, size * 0.22
    )

    # White download arrow: stem, head, base bar.
    painter.setBrush(QBrush(FOREGROUND))
    stem_w = size * 0.12
    stem_top = center_y - size * 0.22
    stem_bottom = center_y + size * 0.02
    painter.drawRoundedRect(
        QRectF(center_x - stem_w / 2, stem_top, stem_w, stem_bottom - stem_top),
        stem_w / 2,
        stem_w / 2,
    )
    head = QPolygonF(
        [
            QPointF(center_x - size * 0.24, center_y - size * 0.02),
            QPointF(center_x + size * 0.24, center_y - size * 0.02),
            QPointF(center_x, center_y + size * 0.24),
        ]
    )
    painter.drawPolygon(head)
    bar_w = size * 0.44
    bar_h = size * 0.10
    painter.drawRoundedRect(
        QRectF(center_x - bar_w / 2, center_y + size * 0.26, bar_w, bar_h), bar_h / 2, bar_h / 2
    )


def render_wizard_image() -> QImage:
    width, height = WIZARD_SIZE
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(BACKGROUND_BOTTOM)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    _paint_background(painter, width, height)

    emblem_size = 96
    _paint_emblem(painter, width / 2, 56 + emblem_size / 2, emblem_size, ACCENT_TOP, ACCENT_BOTTOM)

    accent = QLinearGradient(QPointF(0, 0), QPointF(width, 0))
    accent.setColorAt(0.0, ACCENT_BOTTOM)
    accent.setColorAt(0.5, ACCENT_TOP)
    accent.setColorAt(1.0, ACCENT_BOTTOM)
    painter.fillRect(QRectF(width / 2 - 40, 56 + emblem_size + 18, 80, 2), accent)

    _paint_wordmark(painter, width, 56 + emblem_size + 32, 13)
    painter.end()
    return image


def render_small_image() -> QImage:
    size = SMALL_SIZE[0]
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.fill(HEADER_BACKGROUND)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    _paint_emblem(painter, size / 2, size / 2, size - 6, ACCENT_TOP, ACCENT_BOTTOM)
    painter.end()
    return image


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    # Keep the instance alive for the whole render; destroying it early pulls the
    # font database out from under QPainter.
    app = QGuiApplication.instance() or QGuiApplication([sys.argv[0]])

    output = Path(argv[1])
    output.mkdir(parents=True, exist_ok=True)

    targets = (
        ("installer_sidebar.bmp", render_wizard_image()),
        ("installer_header.bmp", render_small_image()),
    )
    for name, image in targets:
        path = output / name
        if not image.save(str(path), "BMP"):
            print(f"failed to write {path}", file=sys.stderr)
            return 1
        print(f"wrote {path} ({path.stat().st_size} bytes)")
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
