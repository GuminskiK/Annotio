import json
import zipfile
from collections.abc import Callable
from typing import Any

from src.app.core.config import settings


class _MultipartObjectWriter:
    def __init__(
        self,
        client: Any,
        bucket: str,
        object_name: str,
        part_size: int,
    ) -> None:
        self.client = client
        self.bucket = bucket
        self.object_name = object_name
        response = client.create_multipart_upload(
            Bucket=bucket,
            Key=object_name,
            ContentType="application/zip",
            ServerSideEncryption="AES256",
        )
        self.upload_id = str(response["UploadId"])
        self.part_size = part_size
        self.buffer = bytearray()
        self.parts: list[dict[str, Any]] = []
        self.position = 0

    def write(self, data: bytes) -> int:
        view = memoryview(data)
        written = len(view)
        self.position += written
        while view:
            take = min(self.part_size - len(self.buffer), len(view))
            self.buffer.extend(view[:take])
            view = view[take:]
            if len(self.buffer) == self.part_size:
                self._upload_part()
        return written

    def tell(self) -> int:
        return self.position

    def seekable(self) -> bool:
        return False

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None

    def _upload_part(self) -> None:
        part_number = len(self.parts) + 1
        response = self.client.upload_part(
            Bucket=self.bucket,
            Key=self.object_name,
            UploadId=self.upload_id,
            PartNumber=part_number,
            Body=bytes(self.buffer),
        )
        self.parts.append({"PartNumber": part_number, "ETag": str(response["ETag"])})
        self.buffer.clear()

    def complete(self) -> None:
        if self.buffer or not self.parts:
            self._upload_part()
        self.client.complete_multipart_upload(
            Bucket=self.bucket,
            Key=self.object_name,
            UploadId=self.upload_id,
            MultipartUpload={"Parts": self.parts},
        )

    def abort(self) -> None:
        self.client.abort_multipart_upload(
            Bucket=self.bucket,
            Key=self.object_name,
            UploadId=self.upload_id,
        )


def create_zip_archive_sync(
    client: Any,
    bucket: str,
    object_name: str,
    manifest: dict[str, Any],
    files: list[dict[str, Any]],
    progress_callback: Callable[[int], None] | None,
) -> int:
    total_bytes = sum(int(file_entry["size_bytes"]) for file_entry in files)
    part_size = max(
        settings.S3_MULTIPART_PART_SIZE_BYTES,
        (total_bytes + 8999) // 9000,
    )
    writer = _MultipartObjectWriter(
        client,
        bucket,
        object_name,
        part_size,
    )
    try:
        archive = zipfile.ZipFile(
            writer,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            allowZip64=True,
        )
        archive.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2, default=str),
        )
        total_files = len(files)
        copied_bytes = 0
        last_progress = 0
        for index, file_entry in enumerate(files, start=1):
            response = client.get_object(
                Bucket=bucket,
                Key=str(file_entry["storage_path"]),
            )
            body = response["Body"]
            try:
                file_info = zipfile.ZipInfo(str(file_entry["archive_path"]))
                file_info.compress_type = zipfile.ZIP_STORED
                file_info.file_size = int(file_entry["size_bytes"])
                with archive.open(file_info, mode="w", force_zip64=True) as target:
                    while True:
                        chunk = body.read(1024 * 1024)
                        if not chunk:
                            break
                        target.write(chunk)
                        copied_bytes += len(chunk)
                        if progress_callback is not None and total_bytes > 0:
                            progress = round(copied_bytes * 100 / total_bytes)
                            if progress > last_progress:
                                progress_callback(progress)
                                last_progress = progress
            finally:
                body.close()
            if progress_callback is not None and total_bytes == 0:
                progress_callback(round(index * 100 / max(total_files, 1)))
        archive.close()
        writer.complete()
        return writer.position
    except Exception:
        writer.abort()
        raise
