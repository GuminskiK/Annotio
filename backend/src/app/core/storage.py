import asyncio
import threading
import uuid
from pathlib import Path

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
        self.presign_client = boto3.client(
            "s3",
            endpoint_url=settings.S3_PUBLIC_ENDPOINT_URL,
            **credentials,
        )
        self.bucket = settings.MINIO_BUCKET
        self._bucket_ready = False
        self._bucket_lock = threading.Lock()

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
    ) -> str:
        return await asyncio.to_thread(
            self.presign_client.generate_presigned_url,
            "upload_part",
            Params={
                "Bucket": self.bucket,
                "Key": object_name,
                "UploadId": upload_id,
                "PartNumber": part_number,
            },
            ExpiresIn=settings.S3_PRESIGNED_URL_TTL_SECONDS,
        )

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

    async def presigned_download_url(self, object_name: str) -> str:
        await self.ensure_bucket()
        return await asyncio.to_thread(
            self.presign_client.generate_presigned_url,
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": object_name,
                "ResponseContentDisposition": "inline",
            },
            ExpiresIn=settings.S3_PRESIGNED_URL_TTL_SECONDS,
        )


object_storage = ObjectStorage()
