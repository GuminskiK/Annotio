import asyncio
import json
import threading
import uuid
import zipfile
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from src.app.core.config import settings
from src.app.core.logger import get_logger

logger = get_logger(__name__)

S3_CLIENT_CONFIG = Config(
    signature_version="s3v4",
    s3={"addressing_style": "path"},
)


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


class ObjectStorage:
    def __init__(self) -> None:
        credentials = {
            "aws_access_key_id": settings.MINIO_ACCESS_KEY,
            "aws_secret_access_key": settings.MINIO_SECRET_KEY,
            "region_name": settings.MINIO_REGION,
            "config": S3_CLIENT_CONFIG,
        }
        endpoint = settings.MINIO_ENDPOINT
        if "://" not in endpoint:
            endpoint = f"{'https' if settings.MINIO_SECURE else 'http'}://{endpoint}"
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            **credentials,
        )
        public_endpoint = urlsplit(settings.S3_PUBLIC_ENDPOINT_URL)
        self._public_path_prefix = public_endpoint.path.rstrip("/")
        self.presign_client = boto3.client(
            "s3",
            endpoint_url=urlunsplit(
                (public_endpoint.scheme, public_endpoint.netloc, "", "", "")
            ),
            **credentials,
        )
        self.bucket = settings.MINIO_BUCKET
        self._bucket_ready = False
        self._bucket_lock = threading.Lock()

    def _public_url(self, url: str) -> str:
        parts = urlsplit(url)
        return urlunsplit(
            (
                parts.scheme,
                parts.netloc,
                self._public_path_prefix + parts.path,
                parts.query,
                parts.fragment,
            )
        )

    def _ensure_bucket_sync(self) -> None:
        with self._bucket_lock:
            if self._bucket_ready:
                return
            try:
                self.client.head_bucket(Bucket=self.bucket)
            except ClientError as error:
                code = error.response.get("Error", {}).get("Code")
                if code not in {"404", "NoSuchBucket", "NotFound"}:
                    raise
                self.client.create_bucket(Bucket=self.bucket)

            self.client.put_bucket_encryption(
                Bucket=self.bucket,
                ServerSideEncryptionConfiguration={
                    "Rules": [
                        {
                            "ApplyServerSideEncryptionByDefault": {
                                "SSEAlgorithm": "AES256",
                            },
                        },
                    ],
                },
            )
            self.client.put_bucket_cors(
                Bucket=self.bucket,
                CORSConfiguration={
                    "CORSRules": [
                        {
                            "AllowedOrigins": settings.allowed_origins,
                            "AllowedMethods": ["GET", "HEAD", "PUT"],
                            "AllowedHeaders": ["*"],
                            "ExposeHeaders": [
                                "Accept-Ranges",
                                "Content-Length",
                                "Content-Range",
                                "ETag",
                            ],
                            "MaxAgeSeconds": 3600,
                        },
                    ],
                },
            )
            self._bucket_ready = True

    async def ensure_bucket(self) -> None:
        await asyncio.to_thread(self._ensure_bucket_sync)

    async def upload(
        self,
        data: bytes,
        filename: str,
        content_type: str,
        prefix: str = "tasks",
    ) -> str:
        await self.ensure_bucket()
        suffix = Path(filename).suffix.lower()
        object_name = f"{prefix}/{uuid.uuid4()}{suffix}"
        await asyncio.to_thread(
            self.client.put_object,
            Bucket=self.bucket,
            Key=object_name,
            Body=data,
            ContentType=content_type,
            ServerSideEncryption="AES256",
        )
        logger.info(
            "object_storage_uploaded",
            bucket=self.bucket,
            object_name=object_name,
            content_type=content_type,
            size_bytes=len(data),
        )
        return object_name

    async def upload_file(
        self,
        source_path: Path,
        filename: str,
        content_type: str,
        prefix: str = "tasks",
    ) -> str:
        if not source_path.is_file():
            raise FileNotFoundError(f"Media file does not exist: {source_path}")
        await self.ensure_bucket()
        suffix = Path(filename).suffix.lower()
        object_name = f"{prefix}/{uuid.uuid4()}{suffix}"
        await asyncio.to_thread(
            self.client.upload_file,
            str(source_path),
            self.bucket,
            object_name,
            ExtraArgs={
                "ContentType": content_type,
                "ServerSideEncryption": "AES256",
            },
        )
        logger.info(
            "object_storage_uploaded",
            bucket=self.bucket,
            object_name=object_name,
            content_type=content_type,
            size_bytes=source_path.stat().st_size,
        )
        return object_name

    def _download_sync(self, object_name: str) -> tuple[bytes, str]:
        response = self.client.get_object(Bucket=self.bucket, Key=object_name)
        try:
            return response["Body"].read(), response.get(
                "ContentType",
                "application/octet-stream",
            )
        finally:
            response["Body"].close()

    async def download(self, object_name: str) -> tuple[bytes, str]:
        await self.ensure_bucket()
        data, content_type = await asyncio.to_thread(self._download_sync, object_name)
        logger.info(
            "object_storage_downloaded",
            bucket=self.bucket,
            object_name=object_name,
            content_type=content_type,
            size_bytes=len(data),
        )
        return data, content_type

    async def stream_download(self, object_name: str) -> AsyncIterator[bytes]:
        await self.ensure_bucket()
        response = await asyncio.to_thread(
            self.client.get_object,
            Bucket=self.bucket,
            Key=object_name,
        )
        body = response["Body"]
        try:
            while True:
                chunk = await asyncio.to_thread(body.read, 1024 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            await asyncio.to_thread(body.close)

    def _create_zip_archive_sync(
        self,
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
            self.client,
            self.bucket,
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
                response = self.client.get_object(
                    Bucket=self.bucket,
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

    async def create_zip_archive(
        self,
        object_name: str,
        manifest: dict[str, Any],
        files: list[dict[str, Any]],
        progress_callback: Callable[[int], None] | None = None,
    ) -> int:
        await self.ensure_bucket()
        return await asyncio.to_thread(
            self._create_zip_archive_sync,
            object_name,
            manifest,
            files,
            progress_callback,
        )

    async def delete(self, object_name: str) -> None:
        await self.ensure_bucket()
        await asyncio.to_thread(
            self.client.delete_object,
            Bucket=self.bucket,
            Key=object_name,
        )
        logger.info(
            "object_storage_deleted",
            bucket=self.bucket,
            object_name=object_name,
        )

    async def create_multipart_upload(
        self,
        object_name: str,
        content_type: str,
    ) -> str:
        await self.ensure_bucket()
        response = await asyncio.to_thread(
            self.client.create_multipart_upload,
            Bucket=self.bucket,
            Key=object_name,
            ContentType=content_type,
            ServerSideEncryption="AES256",
        )
        return str(response["UploadId"])

    async def presign_upload_part(
        self,
        object_name: str,
        upload_id: str,
        part_number: int,
        expires_in_seconds: int | None = None,
    ) -> str:
        url = await asyncio.to_thread(
            self.presign_client.generate_presigned_url,
            "upload_part",
            Params={
                "Bucket": self.bucket,
                "Key": object_name,
                "UploadId": upload_id,
                "PartNumber": part_number,
            },
            ExpiresIn=min(
                expires_in_seconds or settings.S3_PRESIGNED_URL_TTL_SECONDS,
                settings.S3_PRESIGNED_URL_TTL_SECONDS,
            ),
        )
        return self._public_url(url)

    async def list_uploaded_parts(
        self,
        object_name: str,
        upload_id: str,
    ) -> list[dict[str, int | str]]:
        await self.ensure_bucket()
        response = await asyncio.to_thread(
            self.client.list_parts,
            Bucket=self.bucket,
            Key=object_name,
            UploadId=upload_id,
            MaxParts=1000,
        )
        return [
            {
                "part_number": int(part["PartNumber"]),
                "size_bytes": int(part["Size"]),
                "etag": str(part["ETag"]),
            }
            for part in response.get("Parts", [])
        ]

    async def complete_multipart_upload(
        self,
        object_name: str,
        upload_id: str,
        parts: list[dict[str, int | str]],
    ) -> None:
        await asyncio.to_thread(
            self.client.complete_multipart_upload,
            Bucket=self.bucket,
            Key=object_name,
            UploadId=upload_id,
            MultipartUpload={
                "Parts": [
                    {
                        "PartNumber": int(part["part_number"]),
                        "ETag": str(part["etag"]),
                    }
                    for part in parts
                ],
            },
        )

    async def abort_multipart_upload(
        self,
        object_name: str,
        upload_id: str,
    ) -> None:
        await self.ensure_bucket()
        await asyncio.to_thread(
            self._abort_multipart_upload_sync,
            object_name,
            upload_id,
        )

    def _abort_multipart_upload_sync(
        self,
        object_name: str,
        upload_id: str,
    ) -> None:
        try:
            self.client.abort_multipart_upload(
                Bucket=self.bucket,
                Key=object_name,
                UploadId=upload_id,
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "NoSuchUpload":
                raise

    async def head_object(self, object_name: str) -> dict[str, object]:
        await self.ensure_bucket()
        return await asyncio.to_thread(
            self.client.head_object,
            Bucket=self.bucket,
            Key=object_name,
        )

    async def presigned_download_url(
        self,
        object_name: str,
        expires_in_seconds: int | None = None,
        content_disposition: str = "inline",
        cache_control: str | None = None,
    ) -> str:
        await self.ensure_bucket()
        params = {
            "Bucket": self.bucket,
            "Key": object_name,
            "ResponseContentDisposition": content_disposition,
        }
        if cache_control is not None:
            params["ResponseCacheControl"] = cache_control
        url = await asyncio.to_thread(
            self.presign_client.generate_presigned_url,
            "get_object",
            Params=params,
            ExpiresIn=min(
                expires_in_seconds or settings.S3_PRESIGNED_URL_TTL_SECONDS,
                settings.S3_PRESIGNED_URL_TTL_SECONDS,
            ),
        )
        return self._public_url(url)


object_storage = ObjectStorage()
