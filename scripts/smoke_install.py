"""Exercise a normal installed distribution in an empty workspace."""

from importlib.metadata import version
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from docx import Document
from docx.opc.constants import CONTENT_TYPE as CT
from lxml import etree

from mddocx import Compiler, RenderConfig, __version__, get_public_api_manifest, inspect_docx_bytes
from mddocx.doctor import run_doctor
from mddocx.ooxml.package import CONTENT_TYPES_PART, read_parts, write_parts


def main() -> None:
    assert version("mddocx-native") == __version__
    assert get_public_api_manifest().api_version == "1"
    doctor = run_doctor()
    assert doctor.ok and doctor.mathjax_ready, doctor.to_text()
    assert doctor.svg_support == doctor.csl_support == "ready", doctor.to_text()

    with TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "sample.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24">'
            '<rect width="24" height="24" fill="blue"/></svg>',
            encoding="utf-8",
        )
        (root / "sample.md").write_text(
            "# Editable report\n\nবাংলা English. Equation $x^2$.\n\n"
            "$$\n\\ce{2H2 + O2 -> 2H2O}\n$$\n\n![Blue box](sample.svg)\n\n"
            "<table><tr><th colspan='2'>Heading</th></tr><tr><td>1</td><td>2</td></tr></table>",
            encoding="utf-8",
        )
        command = [sys.executable, "-m", "mddocx", "sample.md", "--json"]
        report = json.loads(subprocess.check_output(command, cwd=root, text=True))
        assert report["status"] == "ok", report
        output = root / "sample.docx"
        inspection = inspect_docx_bytes(output.read_bytes())
        assert inspection.ok and inspection.drawings == inspection.tables == 1
        assert inspection.equations == 2
        result = Compiler().verify(root / "sample.md", output)
        assert result.ok, result.findings

        template = Document()
        template.sections[0].header.paragraphs[0].text = "Company header"
        template_bytes = BytesIO()
        template.save(template_bytes)
        parts = read_parts(template_bytes.getvalue())
        content_types = etree.fromstring(parts[CONTENT_TYPES_PART])
        for item in content_types:
            if item.get("PartName") == "/word/document.xml":
                item.set(
                    "ContentType",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml",
                )
        parts[CONTENT_TYPES_PART] = etree.tostring(content_types)
        template_path = root / "company.dotx"
        original_template = write_parts(parts)
        template_path.write_bytes(original_template)
        compiled = Compiler(RenderConfig(template=template_path)).compile_string(
            "# Template report\n\nNative equation $x^2$."
        )
        rendered = Document(BytesIO(compiled.output_bytes))
        assert rendered.part.content_type == CT.WML_DOCUMENT_MAIN
        assert rendered.sections[0].header.paragraphs[0].text == "Company header"
        assert inspect_docx_bytes(compiled.output_bytes).equations == 1
        assert template_path.read_bytes() == original_template
    print(
        f"Installed mddocx {__version__}: MathJax chemistry, SVG, CSL, HTML tables, "
        "DOTX templates, and verification passed"
    )


if __name__ == "__main__":
    main()
