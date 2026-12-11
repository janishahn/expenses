import logging
from pathlib import Path
from typing import ClassVar, Literal, Optional
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from expenses.core.app_logging import log_event
from expenses.core.config import get_settings
from expenses.db.models import ReceiptAttachment
from expenses.services.common import get_current_user_id, logger


class ReceiptAttachmentService:
    ALLOWED_MIME_TYPES: ClassVar[set[str]] = {
        "application/pdf",
        "image/jpeg",
        "image/png",
        "image/webp",
    }
    THUMBNAILABLE_MIME_TYPES: ClassVar[set[str]] = {
        "image/jpeg",
        "image/png",
        "image/webp",
    }
    THUMBNAIL_MAX_EDGE = 1024
    MAX_ATTACHMENTS_PER_TRANSACTION = 5

    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def _receipts_dir(self) -> Path:
        settings = get_settings()
        settings.receipts_dir.mkdir(parents=True, exist_ok=True)
        return settings.receipts_dir

    def path_for_storage_key(self, storage_key: str) -> Path:
        base = self._receipts_dir()
        resolved = (base / storage_key).resolve()
        if base not in resolved.parents and resolved != base:
            raise ValueError("Invalid storage key")
        return resolved

    def list_for_transaction(self, transaction_id: int) -> list[ReceiptAttachment]:
        stmt = (
            select(ReceiptAttachment)
            .where(
                ReceiptAttachment.user_id == self.user_id,
                ReceiptAttachment.transaction_id == transaction_id,
            )
            .order_by(ReceiptAttachment.created_at.desc(), ReceiptAttachment.id.desc())
        )
        return self.session.scalars(stmt).all()

    def count_for_transaction(self, transaction_id: int) -> int:
        return int(
            self.session.execute(
                select(func.count(ReceiptAttachment.id)).where(
                    ReceiptAttachment.user_id == self.user_id,
                    ReceiptAttachment.transaction_id == transaction_id,
                )
            ).scalar_one()
            or 0
        )

    def generate_storage_key(self, transaction_id: int, original_filename: str) -> str:
        suffix = Path(original_filename).suffix.lower()
        if not suffix:
            suffix = ".bin"
        return f"txn_{transaction_id}/{uuid4().hex}{suffix}"

    def create_metadata(
        self,
        *,
        transaction_id: int,
        storage_key: str,
        original_filename: str,
        mime_type: str,
        size_bytes: int,
        sha256_hex: str,
        replaces: ReceiptAttachment | None = None,
        items_status: Literal["reading"] | None = None,
    ) -> ReceiptAttachment:
        attachment = ReceiptAttachment(
            user_id=self.user_id,
            transaction_id=transaction_id,
            storage_key=storage_key,
            original_filename=original_filename,
            mime_type=mime_type,
            size_bytes=size_bytes,
            sha256_hex=sha256_hex,
            items_status=items_status,
        )
        self.session.add(attachment)
        # A replacement swaps the two rows in one commit; its files go once that lands.
        replaced_files: list[Path] = []
        if replaces is not None:
            replaced_id = replaces.id
            replaced_files = [
                self.path_for_storage_key(replaces.storage_key),
                self.thumbnail_path_for(replaces),
                *self._stale_thumbnails(replaces),
            ]
            self.session.delete(replaces)
        try:
            self.session.commit()
        except Exception:
            # Without its row the new file would be orphaned.
            self.path_for_storage_key(storage_key).unlink(missing_ok=True)
            raise
        self.session.refresh(attachment)
        for path in replaced_files:
            path.unlink(missing_ok=True)
        if replaces is not None:
            log_event(
                logger,
                logging.INFO,
                "attachment_deleted",
                attachment_id=replaced_id,
                transaction_id=attachment.transaction_id,
            )
        log_event(
            logger,
            logging.INFO,
            "attachment_created",
            attachment_id=attachment.id,
            transaction_id=attachment.transaction_id,
            filename=attachment.original_filename,
            mime_type=attachment.mime_type,
            size_bytes=attachment.size_bytes,
            sha256_hex=attachment.sha256_hex,
        )
        return attachment

    def get(self, attachment_id: int) -> ReceiptAttachment:
        attachment = self.session.get(ReceiptAttachment, attachment_id)
        if not attachment or attachment.user_id != self.user_id:
            raise ValueError("Attachment not found")
        return attachment

    def thumbnail_path_for(self, attachment: ReceiptAttachment) -> Path:
        # Ids can be reused after a delete; the file hash ties a thumbnail to its image.
        name = f"{attachment.id}-{attachment.sha256_hex}.webp"
        return self._receipts_dir() / ".thumbnails" / name

    # Thumbnails of earlier attachments with this id: left by a write that
    # raced a delete, or named by id alone before the hash was added.
    def _stale_thumbnails(self, attachment: ReceiptAttachment) -> list[Path]:
        current = self.thumbnail_path_for(attachment)
        directory = current.parent
        return [
            path
            for path in [
                directory / f"{attachment.id}.webp",
                *directory.glob(f"{attachment.id}-*.webp"),
            ]
            if path != current
        ]

    def ensure_thumbnail(self, attachment: ReceiptAttachment) -> Optional[Path]:
        if attachment.mime_type not in self.THUMBNAILABLE_MIME_TYPES:
            return None
        thumb_path = self.thumbnail_path_for(attachment)
        if thumb_path.exists():
            return thumb_path
        for stale in self._stale_thumbnails(attachment):
            stale.unlink(missing_ok=True)
        source_path = self.path_for_storage_key(attachment.storage_key)
        if not source_path.exists():
            return None

        from PIL import Image, ImageOps, UnidentifiedImageError

        settings = get_settings()
        edge = self.THUMBNAIL_MAX_EDGE
        thumb_path.parent.mkdir(parents=True, exist_ok=True)
        # Written aside first, so a request during the encode never serves half a file.
        partial_path = thumb_path.with_name(f"{thumb_path.name}.{uuid4().hex}.partial")
        try:
            with Image.open(source_path) as image:
                pixels = image.width * image.height
                image.draft("RGB", (edge, edge))
                # Baseline JPEGs decode at the reduced draft size. Progressive
                # JPEGs still buffer every source pixel while decoding.
                if not image.info.get("progressive"):
                    pixels = image.width * image.height
                if pixels > settings.receipt_thumbnail_max_pixels:
                    raise ValueError("Attachment image is too large")
                # Phone cameras store photos sideways with an EXIF turn.
                rgb = ImageOps.exif_transpose(image).convert("RGB")
                rgb.thumbnail((edge, edge))
                rgb.save(partial_path, format="WEBP", quality=80, method=4)
            partial_path.replace(thumb_path)
        except Image.DecompressionBombError as exc:
            raise ValueError("Attachment image is too large") from exc
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError("Attachment image cannot be thumbnailed") from exc
        finally:
            partial_path.unlink(missing_ok=True)
        return thumb_path

    def delete(self, attachment_id: int) -> None:
        attachment = self.get(attachment_id)
        filename = attachment.original_filename
        transaction_id = attachment.transaction_id
        path = self.path_for_storage_key(attachment.storage_key)
        if path.exists():
            path.unlink()
        for thumb_path in [
            self.thumbnail_path_for(attachment),
            *self._stale_thumbnails(attachment),
        ]:
            thumb_path.unlink(missing_ok=True)
        self.session.delete(attachment)
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "attachment_deleted",
            attachment_id=attachment_id,
            transaction_id=transaction_id,
            filename=filename,
        )

    def purge_for_transaction_ids(self, transaction_ids: list[int]) -> int:
        if not transaction_ids:
            return 0
        attachments = self.session.scalars(
            select(ReceiptAttachment).where(
                ReceiptAttachment.user_id == self.user_id,
                ReceiptAttachment.transaction_id.in_(transaction_ids),
            )
        ).all()
        for attachment in attachments:
            path = self.path_for_storage_key(attachment.storage_key)
            if path.exists():
                path.unlink()
            self.session.delete(attachment)
        # One directory pass for the batch: "<id>.webp" and "<id>-<hash>.webp".
        purged_ids = {str(attachment.id) for attachment in attachments}
        if purged_ids:
            for thumb_path in (self._receipts_dir() / ".thumbnails").glob("*.webp"):
                if thumb_path.stem.split("-", 1)[0] in purged_ids:
                    thumb_path.unlink(missing_ok=True)
        return len(attachments)
