import asyncio
from typing import Any, Protocol

from botocore.exceptions import ClientError

from src.app.core.config import settings


class StorageContext(Protocol):
    client: Any
    presign_client: Any
    bucket: str

    async def ensure_bucket(self) -> None: ...

    def _public_url(self, url: str) -> str: ...

    def _abort_multipart_upload_sync(
        self, object_name: str, upload_id: str
    ) -> None: ...


class MultipartStorageOperations:
    async def create_multipart_upload(
        self: StorageContext,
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
        self: StorageContext,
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
        self: StorageContext,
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
        self: StorageContext,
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
        self: StorageContext,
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
        self: StorageContext,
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
