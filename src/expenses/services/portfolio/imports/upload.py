import struct
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import PurePosixPath
from typing import BinaryIO

from expenses.core.localization import translate
from expenses.services.portfolio.imports._common import SkipDocument

MAX_DOCUMENTS = 1000
MAX_PDF_BYTES = 5 * 1024 * 1024
_MAX_DIRECTORY_BYTES = 1024 * 1024
_END_OF_DIRECTORY = b"PK\x05\x06"
_ZIP64_LOCATOR = b"PK\x06\x07"


class UploadRefusedError(ValueError):
    pass


@dataclass(frozen=True)
class Document:
    file_name: str
    read: Callable[[], bytes]


def documents(files: list[tuple[str, BinaryIO]]) -> list[Document]:
    found: list[Document] = []
    directories = 0
    for name, file in files:
        lower = name.lower()
        if lower.endswith(".zip"):
            entries, directory_bytes = _archive(name, file)
            found.extend(entries)
            directories += directory_bytes
            if directories > _MAX_DIRECTORY_BYTES:
                raise UploadRefusedError(
                    translate(
                        "These archives hold too many files. Upload fewer at once."
                    )
                )
        elif lower.endswith(".pdf"):
            found.append(Document(_base_name(name), partial(_read_file, file)))
        else:
            raise UploadRefusedError(
                translate(
                    "{name} is not a CSV, PDF or ZIP file. Upload the bank's statements (PDF), ZIP archives of them, or a CSV file.",
                    name=name,
                )
            )
        if len(found) > MAX_DOCUMENTS:
            raise UploadRefusedError(
                translate(
                    "Upload at most {MAX_DOCUMENTS} documents at once.",
                    MAX_DOCUMENTS=MAX_DOCUMENTS,
                )
            )
    return found


def _archive(name: str, file: BinaryIO) -> tuple[list[Document], int]:
    try:
        directory_bytes = _check_directory(name, file)
        archive = zipfile.ZipFile(file)
    except (zipfile.BadZipFile, OSError):
        return [Document(name, partial(_skip, "Not a readable ZIP file"))], 0
    entries = []
    for info in archive.infolist():
        file_name = _base_name(info.filename)
        if info.is_dir() or file_name.startswith(".") or "__MACOSX" in info.filename:
            continue
        if not file_name.lower().endswith(".pdf"):
            entries.append(Document(file_name, partial(_skip, "Not a PDF statement")))
            continue
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            entries.append(
                Document(file_name, partial(_skip, "Packed in an unsupported way"))
            )
            continue
        entries.append(Document(file_name, partial(_read_entry, archive, info)))
    return entries, directory_bytes


def _check_directory(name: str, file: BinaryIO) -> int:
    size = file.seek(0, 2)
    start = max(0, size - 22 - 0xFFFF)
    file.seek(start)
    tail = file.read()
    at = tail.rfind(_END_OF_DIRECTORY)
    if at < 0 or len(tail) - at < 22:
        raise zipfile.BadZipFile
    (directory_bytes,) = struct.unpack_from("<I", tail, at + 12)
    locator_at = start + at - 20
    zip64 = False
    if locator_at >= 0:
        file.seek(locator_at)
        zip64 = file.read(4) == _ZIP64_LOCATOR
    if zip64 or directory_bytes > _MAX_DIRECTORY_BYTES:
        raise UploadRefusedError(
            translate(
                "{name} holds too many files. Upload smaller archives.", name=name
            )
        )
    file.seek(0)
    return directory_bytes


def _read_file(file: BinaryIO) -> bytes:
    content = file.read(MAX_PDF_BYTES + 1)
    if len(content) > MAX_PDF_BYTES:
        raise SkipDocument(
            translate(
                "Larger than {size} MB; not a single statement",
                size=MAX_PDF_BYTES // (1024 * 1024),
            )
        )
    return content


def _read_entry(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    try:
        with archive.open(info) as entry:
            content = entry.read(MAX_PDF_BYTES + 1)
    except RuntimeError as exc:
        raise SkipDocument("Password-protected in the archive") from exc
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as exc:
        raise SkipDocument("Damaged in the archive") from exc
    if len(content) > MAX_PDF_BYTES:
        raise SkipDocument(
            translate(
                "Larger than {size} MB; not a single statement",
                size=MAX_PDF_BYTES // (1024 * 1024),
            )
        )
    return content


def _skip(reason: str) -> bytes:
    raise SkipDocument(reason)


def _base_name(name: str) -> str:
    return PurePosixPath(name.replace("\\", "/")).name
