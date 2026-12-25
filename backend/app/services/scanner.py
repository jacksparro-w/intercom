from dataclasses import dataclass
import socket
import struct
from typing import Optional

from fastapi import HTTPException, status

from app.core.config import get_settings

# Allowed formats per Section 13 + WebM/OGG/WAV for browser MediaRecorder voice messages
ALLOWED_EXTENSIONS: dict[str, set[str]] = {
    "pdf": {"application/pdf"},
    "docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/octet-stream",
    },
    "xlsx": {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip",
        "application/octet-stream",
    },
    "pptx": {
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/zip",
        "application/octet-stream",
    },
    "png": {"image/png"},
    "jpg": {"image/jpeg"},
    "jpeg": {"image/jpeg"},
    "mp4": {"video/mp4"},
    "mp3": {"audio/mpeg", "audio/mp3"},
    "zip": {"application/zip", "application/x-zip-compressed"},
    "webm": {"audio/webm", "video/webm"},
    "ogg": {"audio/ogg"},
    "wav": {"audio/wav", "audio/x-wav"},
}

EICAR_SIGNATURE = (
    b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
)


@dataclass
class ScanVerdict:
    clean: bool
    engine: str
    detail: str


def validate_file_type_and_magic(
    filename: str, declared_mime: Optional[str], content: bytes
) -> tuple[str, str]:
    settings = get_settings()
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum upload size of {settings.max_upload_size_mb} MB.",
        )

    if "." not in filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must have a valid extension.",
        )
    ext = filename.rsplit(".", 1)[-1].lower().strip()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '.{ext}'.",
        )

    mime = (declared_mime or "application/octet-stream").split(";")[0].strip().lower()
    if mime not in ALLOWED_EXTENSIONS[ext]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"MIME type '{mime}' does not match '.{ext}' format.",
        )

    # Reject disguised Windows PE / ELF / Mach-O executables regardless of extension
    if content.startswith((b"MZ", b"\x7fELF", b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Executable binary headers are prohibited.",
        )

    # Magic-byte verification for binary formats
    if ext == "pdf" and not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Invalid PDF file header.")
    if ext == "png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(status_code=400, detail="Invalid PNG file header.")
    if ext in ("jpg", "jpeg") and not content.startswith(b"\xff\xd8\xff"):
        raise HTTPException(status_code=400, detail="Invalid JPEG file header.")
    if ext in ("zip", "docx", "xlsx", "pptx") and not content.startswith(b"PK\x03\x04"):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid archive/OOXML magic header for '.{ext}'.",
        )
    if ext == "mp4" and b"ftyp" not in content[:32]:
        raise HTTPException(status_code=400, detail="Invalid MP4 container header.")
    if ext == "mp3" and not (
        content.startswith(b"ID3")
        or (len(content) >= 2 and content[0] == 0xFF and (content[1] & 0xE0) == 0xE0)
    ):
        raise HTTPException(status_code=400, detail="Invalid MP3 audio header.")
    if ext == "webm" and not content.startswith(b"\x1a\x45\xdf\xa3"):
        raise HTTPException(status_code=400, detail="Invalid WebM media header.")
    if ext == "ogg" and not content.startswith(b"OggS"):
        raise HTTPException(status_code=400, detail="Invalid Ogg audio header.")
    if ext == "wav" and not (content.startswith(b"RIFF") and b"WAVE" in content[:16]):
        raise HTTPException(status_code=400, detail="Invalid WAV audio header.")

    canonical_mime = {
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    }.get(ext, mime)

    return ext, canonical_mime


def scan_bytes_for_malware(content: bytes) -> ScanVerdict:
    settings = get_settings()

    # 1. Try live ClamAV clamd INSTREAM socket first
    try:
        with socket.create_connection(
            (settings.clamav_host, settings.clamav_port), timeout=1.5
        ) as sock:
            sock.sendall(b"zINSTREAM\0")
            chunk_size = 16384
            for offset in range(0, len(content), chunk_size):
                chunk = content[offset : offset + chunk_size]
                sock.sendall(struct.pack("!I", len(chunk)) + chunk)
            sock.sendall(struct.pack("!I", 0))
            reply = sock.recv(1024).decode("utf-8", errors="ignore").strip("\0\r\n ")
            if "FOUND" in reply:
                return ScanVerdict(clean=False, engine="clamav", detail=reply)
            return ScanVerdict(clean=True, engine="clamav", detail=reply or "stream: OK")
    except OSError:
        if settings.require_clamav_daemon:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Malware scanning service (ClamAV) is required and unreachable.",
            )

    # 2. Documented deterministic signature & heuristic fallback when ClamAV daemon is offline
    if EICAR_SIGNATURE in content:
        return ScanVerdict(
            clean=False,
            engine="signature_guard",
            detail="EICAR-Test-Signature FOUND",
        )
    return ScanVerdict(
        clean=True,
        engine="signature_guard (clamd offline)",
        detail="Magic-byte & signature verification passed",
    )
