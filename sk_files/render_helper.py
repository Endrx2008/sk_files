# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Makes PDF, ODT and HTML from Markdown (or HTML) with Qt, in its own process: the sidebar lives
inside Nemo (GTK), where Qt cannot be loaded.

    python3 -I render_helper.py SUFFIX TITLE  < text  > file bytes
Exit code 2 and a message on stderr when it fails."""

import os
import re
import sys


def render(suffix: str, title: str, content: str) -> bytes:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QMarginsF
    from PyQt6.QtGui import QGuiApplication, QPageLayout, QPageSize, QPdfWriter, QTextDocument, QTextDocumentWriter
    app = QGuiApplication.instance() or QGuiApplication(["sk_files-render"])  # noqa: F841 - fonts need it
    doc = QTextDocument()
    looks_html = bool(re.search(r"<(html|body|p|h[1-6]|table|div)\b", content, re.I))
    if looks_html:
        doc.setHtml(content)
    else:
        doc.setMarkdown(content)
    if suffix in (".html", ".htm"):
        return (content if looks_html else doc.toHtml()).encode("utf-8")
    buf = QByteArray()
    dev = QBuffer(buf)
    dev.open(QIODevice.OpenModeFlag.WriteOnly)
    if suffix == ".odt":
        if not QTextDocumentWriter(dev, QByteArray(b"ODF")).write(doc):
            raise RuntimeError("Qt could not write the ODT file")
    elif suffix == ".pdf":
        w = QPdfWriter(dev)
        w.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        w.setPageMargins(QMarginsF(18, 18, 18, 18), QPageLayout.Unit.Millimeter)
        w.setTitle(title)
        w.setCreator("sk_files (SKAI)")
        doc.print(w)
        del w  # finishes the PDF
    else:
        raise ValueError(f"unknown format {suffix}")
    dev.close()
    return bytes(buf)


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: render_helper.py SUFFIX TITLE < text", file=sys.stderr)
        return 2
    try:
        data = render(sys.argv[1].lower(), sys.argv[2], sys.stdin.read())
    except Exception as e:  # noqa: BLE001 - reported to the caller
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
