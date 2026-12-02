from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4


class LocalFileStorage:
    """Stores original uploaded files outside the temporary processing area."""

    def __init__(
        self,
        base_dir: str | Path | None = None,
    ) -> None:
        configured_dir = (
            base_dir
            or os.getenv(
                "UPLOAD_DIR",
                "backend/storage/uploads",
            )
        )

        self.base_dir = Path(configured_dir).resolve()

    def save(
        self,
        filename: str,
        file_bytes: bytes,
    ) -> str:
        if not filename or not filename.strip():
            raise ValueError("Filename is required.")

        if not isinstance(file_bytes, bytes):
            raise TypeError("File content must be bytes.")

        if not file_bytes:
            raise ValueError("Cannot store an empty file.")

        extension = Path(filename).suffix.lower()
        stored_name = f"{uuid4().hex}{extension}"

        self.base_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        destination = self.base_dir / stored_name
        temporary = self.base_dir / f"{stored_name}.tmp"

        try:
            temporary.write_bytes(file_bytes)
            temporary.replace(destination)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise

        return str(destination)

    def read(self, storage_path: str) -> bytes:
        path = Path(storage_path).resolve()

        if not path.is_relative_to(self.base_dir):
            raise ValueError("Invalid storage path.")

        if not path.is_file():
            raise FileNotFoundError(
                "The original uploaded file is unavailable."
            )

        return path.read_bytes()

    def delete(self, storage_path: str) -> None:
        path = Path(storage_path).resolve()

        if not path.is_relative_to(self.base_dir):
            raise ValueError("Invalid storage path.")

        path.unlink(missing_ok=True)