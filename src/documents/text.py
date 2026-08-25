"""Turn local files into page-aware text without losing processing status."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Callable
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile


@dataclass
class DocumentText:
    source_path: str
    file_type: str
    status: str
    method: str | None = None
    pages: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def text(self) -> str:
        return "\n\n".join(page.strip() for page in self.pages if page.strip())

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["text"] = self.text
        return data


def _command(name: str) -> str | None:
    """Find an OCR binary on PATH or beside the active Conda environment."""

    found = shutil.which(name)
    if found:
        return found
    python_dir = Path(sys.executable).resolve().parent
    candidates = (
        python_dir / name,
        python_dir / f"{name}.exe",
        python_dir / "Library" / "bin" / name,
        python_dir / "Library" / "bin" / f"{name}.exe",
        python_dir.parent / "Library" / "bin" / name,
        python_dir.parent / "Library" / "bin" / f"{name}.exe",
    )
    return next((str(path) for path in candidates if path.exists()), None)


def _office_text(
    path: Path,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> DocumentText:
    converter = _command("soffice") or _command("libreoffice")
    file_type = path.suffix.lower().lstrip(".") or "office"
    if not converter:
        return DocumentText(
            source_path=str(path),
            file_type=file_type,
            status="conversion_unavailable",
            method="soffice",
            error="缺少 DOC/WPS 转换依赖: soffice 或 libreoffice",
        )
    try:
        with tempfile.TemporaryDirectory(prefix="tender-office-") as temp_dir:
            run(
                [converter, "--headless", "--convert-to", "txt:Text", "--outdir", temp_dir, str(path)],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            output = Path(temp_dir) / f"{path.stem}.txt"
            if not output.exists():
                raise RuntimeError("soffice 未生成文本文件")
            content = output.read_text(encoding="utf-8", errors="replace")
    except (OSError, subprocess.CalledProcessError, RuntimeError) as exc:
        return DocumentText(
            source_path=str(path),
            file_type=file_type,
            status="conversion_failed",
            method="soffice",
            error=str(exc),
        )
    return DocumentText(
        source_path=str(path),
        file_type=file_type,
        status="text_extracted",
        method="soffice",
        pages=[content],
    )


def _ocr_environment() -> dict[str, str]:
    env = os.environ.copy()
    python_dir = Path(sys.executable).resolve().parent
    for tessdata in (
        python_dir / "share" / "tessdata",
        python_dir.parent / "share" / "tessdata",
    ):
        if tessdata.exists():
            env["TESSDATA_PREFIX"] = str(tessdata)
            break
    return env


def _read_plain_text(path: Path) -> DocumentText:
    try:
        content = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        content = path.read_text(encoding="gb18030", errors="replace")
    return DocumentText(
        source_path=str(path),
        file_type=path.suffix.lower().lstrip("."),
        status="text_extracted",
        method="plain_text",
        pages=[content],
    )


def _read_xlsx(path: Path) -> DocumentText:
    try:
        from openpyxl import load_workbook

        workbook = load_workbook(path, read_only=True, data_only=True)
        pages = [
            "\n".join(
                "\t".join("" if value is None else str(value) for value in row)
                for row in sheet.iter_rows(values_only=True)
            )
            for sheet in workbook.worksheets
        ]
    except Exception as exc:  # noqa: BLE001 - preserve one-file failure in metadata
        return DocumentText(
            source_path=str(path),
            file_type="xlsx",
            status="text_failed",
            method="openpyxl",
            error=f"XLSX 文本读取失败: {exc}",
        )
    return DocumentText(
        source_path=str(path),
        file_type="xlsx",
        status="text_extracted",
        method="openpyxl",
        pages=pages,
    )


def _ocr_image(
    path: Path,
    *,
    language: str = "chi_sim+eng",
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> DocumentText:
    tesseract = _command("tesseract")
    if not tesseract:
        return DocumentText(
            source_path=str(path),
            file_type=path.suffix.lower().lstrip(".") or "image",
            status="ocr_unavailable",
            method="ocr",
            error="缺少 OCR 依赖: tesseract",
        )
    try:
        result = run(
            [tesseract, str(path), "stdout", "-l", language],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_ocr_environment(),
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        return DocumentText(
            source_path=str(path),
            file_type=path.suffix.lower().lstrip(".") or "image",
            status="ocr_failed",
            method="tesseract",
            error=str(exc),
        )
    return DocumentText(
        source_path=str(path),
        file_type=path.suffix.lower().lstrip(".") or "image",
        status="ocr_extracted",
        method="tesseract",
        pages=[result.stdout or ""],
    )


def _read_docx(path: Path) -> DocumentText:
    try:
        with ZipFile(path) as archive:
            names = ["word/document.xml"] + sorted(
                name
                for name in archive.namelist()
                if name.startswith(("word/header", "word/footer")) and name.endswith(".xml")
            )
            pages = []
            for name in names:
                root = ElementTree.fromstring(archive.read(name))
                paragraphs = [
                    "".join(node.text or "" for node in paragraph.iter() if node.tag.endswith("}t"))
                    for paragraph in root.iter()
                    if paragraph.tag.endswith("}p")
                ]
                pages.append("\n".join(item for item in paragraphs if item.strip()))
    except (BadZipFile, KeyError, OSError, ElementTree.ParseError) as exc:
        return DocumentText(
            source_path=str(path),
            file_type="docx",
            status="text_failed",
            method="docx_xml",
            error=f"DOCX 文本读取失败: {exc}",
        )
    return DocumentText(
        source_path=str(path),
        file_type="docx",
        status="text_extracted",
        method="docx_xml",
        pages=pages,
    )


def _ocr_pdf(
    path: Path,
    page_count: int,
    *,
    language: str = "chi_sim+eng",
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> DocumentText:
    converter = _command("pdftoppm")
    tesseract = _command("tesseract")
    if not converter or not tesseract:
        missing = ", ".join(
            name for name, value in (("pdftoppm", converter), ("tesseract", tesseract)) if not value
        )
        return DocumentText(
            source_path=str(path),
            file_type="pdf",
            status="ocr_unavailable",
            method="ocr",
            pages=[""] * page_count,
            error=f"缺少 OCR 依赖: {missing}",
        )

    pages: list[str] = []
    ocr_env = _ocr_environment()
    try:
        with tempfile.TemporaryDirectory(prefix="tender-ocr-") as temp_dir:
            prefix = str(Path(temp_dir) / "page")
            for page_no in range(1, page_count + 1):
                run(
                    [
                        converter,
                        "-png",
                        "-r",
                        "200",
                        "-f",
                        str(page_no),
                        "-l",
                        str(page_no),
                        str(path),
                        prefix,
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                image = Path(f"{prefix}-{page_no:02d}.png")
                if not image.exists():
                    matches = sorted(Path(temp_dir).glob(f"page-{page_no}*.png"))
                    image = matches[0] if matches else image
                if not image.exists():
                    raise RuntimeError(f"pdftoppm 未生成第 {page_no} 页图片")
                result = run(
                    [tesseract, str(image), "stdout", "-l", language],
                    check=True,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=ocr_env,
                )
                pages.append(result.stdout or "")
    except (OSError, subprocess.CalledProcessError, RuntimeError) as exc:
        return DocumentText(
            source_path=str(path),
            file_type="pdf",
            status="ocr_failed",
            method="ocr",
            pages=pages,
            error=str(exc),
        )
    return DocumentText(
        source_path=str(path),
        file_type="pdf",
        status="ocr_extracted",
        method="tesseract",
        pages=pages,
    )


def extract_document_text(
    path: Path,
    *,
    enable_ocr: bool = True,
    ocr_language: str = "chi_sim+eng",
) -> DocumentText:
    """Extract text; OCR is attempted only when PDF text is effectively empty."""

    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md", ".csv", ".json", ".html", ".htm"}:
        return _read_plain_text(path)
    if suffix == ".docx":
        return _read_docx(path)
    if suffix in {".doc", ".wps", ".xls"}:
        return _office_text(path)
    if suffix == ".xlsx":
        return _read_xlsx(path)
    if suffix in {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"}:
        return _ocr_image(path, language=ocr_language) if enable_ocr else DocumentText(
            source_path=str(path),
            file_type=suffix.lstrip("."),
            status="ocr_required",
            error="图片未提取文本，且任务配置已关闭 OCR",
        )
    if suffix != ".pdf":
        return DocumentText(
            source_path=str(path),
            file_type=suffix.lstrip(".") or "unknown",
            status="unsupported",
            error=f"暂不支持文件类型: {suffix or 'unknown'}",
        )

    try:
        from pypdf import PdfReader
    except ImportError:
        return DocumentText(
            source_path=str(path),
            file_type="pdf",
            status="parser_unavailable",
            error="缺少 pypdf，请安装项目依赖后重试",
        )
    try:
        reader = PdfReader(str(path))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:  # noqa: BLE001 - preserve one-file failure in metadata
        return DocumentText(
            source_path=str(path),
            file_type="pdf",
            status="text_failed",
            method="pypdf",
            error=f"PDF 文本读取失败: {exc}",
        )

    if len("".join(pages).strip()) >= 20:
        return DocumentText(
            source_path=str(path),
            file_type="pdf",
            status="text_extracted",
            method="pypdf",
            pages=pages,
        )
    if not enable_ocr:
        return DocumentText(
            source_path=str(path),
            file_type="pdf",
            status="ocr_required",
            method="pypdf",
            pages=pages,
            error="PDF 没有足够文本，且任务配置已关闭 OCR",
        )
    return _ocr_pdf(path, len(pages), language=ocr_language)
