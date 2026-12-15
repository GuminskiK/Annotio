import io
import json
from pathlib import Path
from typing import Any
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import pytest
from botocore.exceptions import ClientError

from src.app.core.storage import object_storage
from src.app.modules.auth.services.email_service import fm


class FakeAsyncRedis:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.expires: dict[str, int] = {}

    async def set(self, name: str, value: Any, ex: int | None = None, **_: Any) -> bool:
        if _.get("nx") and name in self.data:
            return False
        self.data[name] = value
        if ex is not None:
            self.expires[name] = ex
        return True

    async def setex(self, name: str, time: int, value: Any) -> bool:
        return await self.set(name, value, ex=time)

    async def get(self, name: str) -> Any:
        return self.data.get(name)

    async def getdel(self, name: str) -> Any:
        self.expires.pop(name, None)
        return self.data.pop(name, None)

    async def delete(self, *names: str) -> int:
        deleted = 0
        for name in names:
            if name in self.data:
                deleted += 1
            self.data.pop(name, None)
            self.expires.pop(name, None)
        return deleted

    async def exists(self, name: str) -> int:
        return int(name in self.data)

    async def expire(self, name: str, time: int) -> bool:
        if name not in self.data:
            return False
        self.expires[name] = time
        return True

    async def ttl(self, name: str) -> int:
        return self.expires.get(name, -1)

    async def sadd(self, name: str, *values: str) -> int:
        current = self.data.setdefault(name, set())
        before = len(current)
        current.update(values)
        return len(current) - before

    async def smembers(self, name: str) -> set[str]:
        return self.data.get(name, set())

    async def srem(self, name: str, *values: str) -> int:
        current = self.data.get(name, set())
        removed = 0
        for value in values:
            if value in current:
                current.remove(value)
                removed += 1
        return removed

    async def hset(self, name: str, mapping: dict[str, Any]) -> int:
        current = self.data.setdefault(name, {})
        current.update(mapping)
        return len(mapping)

    async def hget(self, name: str, key: str) -> Any:
        return self.data.get(name, {}).get(key)

    async def hgetall(self, name: str) -> dict[str, Any]:
        return self.data.get(name, {})

    async def sismember(self, name: str, value: str) -> bool:
        return value in self.data.get(name, set())

    async def aclose(self) -> None:
        return None

class FakeMailpit:
    def __init__(self) -> None:
        self.messages: list[Any] = []

    async def send_message(self, message: Any, *args: Any, **kwargs: Any) -> None:
        self.messages.append(message)


class FakeObjectStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.presigned_download_ttls: list[int | None] = []
        self.presigned_download_dispositions: list[str] = []
        self.presigned_download_cache_controls: list[str | None] = []
        self.multipart_uploads: dict[
            str, tuple[str, str, dict[int, tuple[bytes, str]]]
        ] = {}

    async def ensure_bucket(self) -> None:
        return None

    async def upload(self, data: bytes, filename: str, content_type: str, prefix: str = "tasks") -> str:
        object_name = f"{prefix}/{uuid4()}/{filename}"
        self.objects[object_name] = (data, content_type)
        return object_name

    async def upload_file(
        self,
        source_path: Path,
        filename: str,
        content_type: str,
        prefix: str = "tasks",
    ) -> str:
        return await self.upload(
            source_path.read_bytes(),
            filename,
            content_type,
            prefix,
        )

    async def download(self, object_name: str) -> tuple[bytes, str]:
        return self.objects[object_name]

    async def stream_download(self, object_name: str):
        data, _ = self.objects[object_name]
        for offset in range(0, len(data), 1024 * 1024):
            yield data[offset : offset + 1024 * 1024]

    async def create_zip_archive(
        self,
        object_name: str,
        manifest: dict[str, Any],
        files: list[dict[str, Any]],
        progress_callback=None,
    ) -> int:
        archive_buffer = io.BytesIO()
        with ZipFile(archive_buffer, mode="w", compression=ZIP_DEFLATED) as archive:
            archive.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2, default=str),
            )
            total_files = len(files)
            for index, file_entry in enumerate(files, start=1):
                file_info = ZipInfo(str(file_entry["archive_path"]))
                file_info.compress_type = ZIP_STORED
                archive.writestr(
                    file_info,
                    self.objects[str(file_entry["storage_path"])][0],
                )
                if progress_callback is not None:
                    progress_callback(round(index * 100 / max(total_files, 1)))
        archive_bytes = archive_buffer.getvalue()
        self.objects[object_name] = (archive_bytes, "application/zip")
        return len(archive_bytes)

    async def delete(self, object_name: str) -> None:
        self.objects.pop(object_name, None)

    async def create_multipart_upload(
        self,
        object_name: str,
        content_type: str,
    ) -> str:
        upload_id = str(uuid4())
        self.multipart_uploads[upload_id] = (object_name, content_type, {})
        return upload_id

    async def presign_upload_part(
        self,
        object_name: str,
        upload_id: str,
        part_number: int,
        expires_in_seconds: int | None = None,
    ) -> str:
        return f"https://storage.local/{upload_id}/{object_name}/{part_number}"

    async def list_uploaded_parts(
        self,
        object_name: str,
        upload_id: str,
    ) -> list[dict[str, int | str]]:
        upload = self.multipart_uploads.get(upload_id)
        if upload is None or upload[0] != object_name:
            raise ClientError(
                {"Error": {"Code": "NoSuchUpload"}},
                "ListParts",
            )
        return [
            {
                "part_number": part_number,
                "size_bytes": len(data),
                "etag": etag,
            }
            for part_number, (data, etag) in sorted(upload[2].items())
        ]

    def add_uploaded_part(self, upload_id: str, part_number: int, data: bytes) -> None:
        self.multipart_uploads[upload_id][2][part_number] = (
            data,
            f'"part-{part_number}-{len(data)}"',
        )

    async def complete_multipart_upload(
        self,
        object_name: str,
        upload_id: str,
        parts: list[dict[str, int | str]],
    ) -> None:
        upload = self.multipart_uploads[upload_id]
        if upload[0] != object_name:
            raise ValueError("Multipart upload object key mismatch")
        content = bytearray()
        for requested_part in parts:
            part_number = int(requested_part["part_number"])
            data, etag = upload[2][part_number]
            if str(requested_part["etag"]) != etag:
                raise ValueError("Multipart part ETag mismatch")
            content.extend(data)
        self.objects[object_name] = (bytes(content), upload[1])
        del self.multipart_uploads[upload_id]

    async def abort_multipart_upload(self, object_name: str, upload_id: str) -> None:
        upload = self.multipart_uploads.get(upload_id)
        if upload is not None and upload[0] == object_name:
            del self.multipart_uploads[upload_id]

    async def head_object(self, object_name: str) -> dict[str, object]:
        stored_object = self.objects.get(object_name)
        if stored_object is None:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"ContentLength": len(stored_object[0])}

    async def presigned_download_url(
        self,
        object_name: str,
        expires_in_seconds: int | None = None,
        content_disposition: str = "inline",
        cache_control: str | None = None,
    ) -> str:
        self.presigned_download_ttls.append(expires_in_seconds)
        self.presigned_download_dispositions.append(content_disposition)
        self.presigned_download_cache_controls.append(cache_control)
        return f"https://storage.local/{object_name}"


@pytest.fixture
def fake_redis() -> FakeAsyncRedis:
    return FakeAsyncRedis()


@pytest.fixture
def mailpit(monkeypatch: pytest.MonkeyPatch) -> FakeMailpit:
    fake = FakeMailpit()
    monkeypatch.setattr(fm, "send_message", fake.send_message)
    return fake


@pytest.fixture
def localstack(monkeypatch: pytest.MonkeyPatch) -> FakeObjectStorage:
    fake = FakeObjectStorage()
    monkeypatch.setattr(object_storage, "ensure_bucket", fake.ensure_bucket)
    monkeypatch.setattr(object_storage, "upload", fake.upload)
    monkeypatch.setattr(object_storage, "upload_file", fake.upload_file)
    monkeypatch.setattr(object_storage, "download", fake.download)
    monkeypatch.setattr(object_storage, "stream_download", fake.stream_download)
    monkeypatch.setattr(object_storage, "create_zip_archive", fake.create_zip_archive)
    monkeypatch.setattr(object_storage, "delete", fake.delete)
    monkeypatch.setattr(
        object_storage,
        "create_multipart_upload",
        fake.create_multipart_upload,
    )
    monkeypatch.setattr(
        object_storage,
        "presign_upload_part",
        fake.presign_upload_part,
    )
    monkeypatch.setattr(
        object_storage,
        "list_uploaded_parts",
        fake.list_uploaded_parts,
    )
    monkeypatch.setattr(
        object_storage,
        "complete_multipart_upload",
        fake.complete_multipart_upload,
    )
    monkeypatch.setattr(
        object_storage,
        "abort_multipart_upload",
        fake.abort_multipart_upload,
    )
    monkeypatch.setattr(object_storage, "head_object", fake.head_object)
    monkeypatch.setattr(
        object_storage,
        "presigned_download_url",
        fake.presigned_download_url,
    )
    return fake


@pytest.fixture
def s3_storage(localstack: FakeObjectStorage) -> FakeObjectStorage:
    return localstack
