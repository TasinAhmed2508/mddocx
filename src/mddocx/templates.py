"""Validated DOCX/DOTX loading shared by rendering and template inspection."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from docx import Document
from docx.document import Document as WordDocument
from docx.opc.constants import CONTENT_TYPE as CT
from lxml import etree

from .config import ValidationConfig
from .diagnostics import Diagnostic, MddocxError
from .input_versions import read_input_bytes
from .ooxml.package import CONTENT_TYPES_PART, CT_NS, read_parts, write_parts
from .validation import validated_docx_parts

_DOTX_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml"


def load_template(path: str | Path, validation: ValidationConfig | None = None) -> WordDocument:
    template = Path(path).expanduser().resolve()
    if not template.is_file():
        raise MddocxError(
            Diagnostic(
                "error", "CONFIG301", f"Word template not found: {template.name}", str(template)
            )
        )
    if template.suffix.lower() not in {".docx", ".dotx"}:
        raise MddocxError(
            Diagnostic(
                "error", "CONFIG302", "Template must be a .docx or .dotx file.", str(template)
            )
        )
    try:
        blob = read_input_bytes(template)
        roots = validated_docx_parts(blob, validation or ValidationConfig())
        content_types = roots[CONTENT_TYPES_PART]
        for item in content_types.iterfind(f"{{{CT_NS}}}Override"):
            if (
                item.get("PartName") == "/word/document.xml"
                and item.get("ContentType") == _DOTX_MAIN
            ):
                # python-docx accepts document parts; normalize only the in-memory copy.
                item.set("ContentType", CT.WML_DOCUMENT_MAIN)
                parts = read_parts(blob)
                parts[CONTENT_TYPES_PART] = etree.tostring(
                    content_types, xml_declaration=True, encoding="UTF-8", standalone=True
                )
                blob = write_parts(parts)
                break
        document = Document(BytesIO(blob))
        for section in document.sections:
            for attribute in (
                "page_width",
                "page_height",
                "top_margin",
                "bottom_margin",
                "left_margin",
                "right_margin",
                "header_distance",
                "footer_distance",
                "gutter",
            ):
                # Validate numeric properties before a later renderer dereferences them.
                getattr(section, attribute)
        return document
    except MddocxError as exc:
        if exc.diagnostic.source_file is None:
            exc.diagnostic.source_file = str(template)
        raise
    except Exception as exc:
        raise MddocxError(
            Diagnostic(
                "error",
                "DOCX301",
                f"Unable to open template: {template.name}",
                str(template),
                remediation="Repair or replace the Word template, then retry the conversion.",
            )
        ) from exc
