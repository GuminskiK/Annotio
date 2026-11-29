from typing import Any
from uuid import uuid4
from src.app.core.storage import object_storage
from src.app.modules.auth.services.email_service import fm
import pytest

class FakeAsyncRedis:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.expires: dict[str, int] = {}

    async def set(self, name: str, value: Any, ex: int | None = None, **_: Any) -> bool:
        self.data[name] = value
        if ex is not None:
            self.expires[name] = ex
        return True

    async def setex(self, name: str, time: int, value: Any) -> bool:
        return await self.set(name, value, ex=time)

    async def get(self, name: str) -> Any:
        return self.data.get(name)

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

    async def ensure_bucket(self) -> None:
        return None

    async def upload(self, data: bytes, filename: str, content_type: str, prefix: str = "tasks") -> str:
        object_name = f"{prefix}/{uuid4()}/{filename}"
        self.objects[object_name] = (data, content_type)
        return object_name

    async def download(self, object_name: str) -> tuple[bytes, str]:
        return self.objects[object_name]

    async def delete(self, object_name: str) -> None:
        self.objects.pop(object_name, None)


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
    monkeypatch.setattr(object_storage, "download", fake.download)
    monkeypatch.setattr(object_storage, "delete", fake.delete)
    return fake


@pytest.fixture
def s3_storage(localstack: FakeObjectStorage) -> FakeObjectStorage:
    return localstack
