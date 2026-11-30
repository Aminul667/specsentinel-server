"""Your profile: phone number and profile image. Needs Postgres; storage is faked in memory."""

import io
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from PIL import Image

from app.core.exceptions.app_error import AppError
from app.core.storage import FileStorage, configured_storage, get_storage
from app.main import app
from tests.conftest import UserFactory, login


class MemoryStorage(FileStorage):
    """R2 in memory: what was stored, and what was deleted."""

    def __init__(self) -> None:
        super().__init__(client=None, bucket="test", public_url="https://files.example.com")  # type: ignore[arg-type]
        self.files: dict[str, bytes] = {}
        self.deleted: list[str] = []

    async def put(self, key: str, data: bytes, content_type: str) -> str:
        self.files[key] = data
        return self.url_of(key)

    async def delete_url(self, url: str | None) -> None:
        key = self.key_of(url)
        if key is not None:
            self.deleted.append(key)
            self.files.pop(key, None)


@pytest.fixture
def storage() -> Iterator[MemoryStorage]:
    fake = MemoryStorage()
    app.dependency_overrides[get_storage] = lambda: fake
    app.dependency_overrides[configured_storage] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_storage, None)
    app.dependency_overrides.pop(configured_storage, None)


def image_bytes(fmt: str = "PNG", size: tuple[int, int] = (800, 400)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (20, 120, 140)).save(out, fmt)
    return out.getvalue()


def upload(content: bytes, name: str = "me.png", kind: str = "image/png") -> dict[str, Any]:
    return {"files": {"file": (name, content, kind)}}


async def test_phone_number_is_optional_validated_and_private(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")

    saved = await client.patch("/v1/users/me", json={"phone": " +880 1712-345678 "})
    assert saved.status_code == 200, saved.text
    assert saved.json()["phone"] == "+8801712345678"  # stored in international form
    assert (await client.get("/v1/auth/me")).json()["phone"] == "+8801712345678"

    # Without a country code, or not a real number: refused
    for wrong in ["01712345678", "+880 12"]:
        assert (await client.patch("/v1/users/me", json={"phone": wrong})).status_code == 422

    # Changing the name keeps it; blank removes it
    renamed = await client.patch("/v1/users/me", json={"name": "Ann B"})
    assert renamed.json()["phone"] == "+8801712345678"
    cleared = await client.patch("/v1/users/me", json={"phone": ""})
    assert cleared.json()["phone"] is None


async def test_profile_image_is_squared_stored_and_replaced(
    client: httpx.AsyncClient, make_user: UserFactory, storage: MemoryStorage
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")

    first = await client.put("/v1/users/me/image", **upload(image_bytes()))
    assert first.status_code == 200, first.text
    url = first.json()["imageUrl"]
    assert url.startswith("https://files.example.com/avatars/")
    assert url.endswith(".webp")
    [(key, stored)] = storage.files.items()
    with Image.open(io.BytesIO(stored)) as image:
        assert (image.format, image.size) == ("WEBP", (256, 256))

    # A new one replaces it, and the old file is deleted
    second = await client.put(
        "/v1/users/me/image", **upload(image_bytes("JPEG"), "me.jpg", "image/jpeg")
    )
    assert second.json()["imageUrl"] != url
    assert storage.deleted == [key]

    # Removing it: initials again, and the file is deleted
    removed = await client.delete("/v1/users/me/image")
    assert removed.json()["imageUrl"] is None
    assert storage.files == {}


async def test_only_real_images_of_a_reasonable_size(
    client: httpx.AsyncClient, make_user: UserFactory, storage: MemoryStorage
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")

    not_image = await client.put("/v1/users/me/image", **upload(b"%PDF-1.7 hello", "me.png"))
    assert not_image.status_code == 422
    gif = await client.put(
        "/v1/users/me/image", **upload(image_bytes("GIF"), "me.gif", "image/gif")
    )
    assert gif.status_code == 422
    huge = await client.put("/v1/users/me/image", **upload(b"x" * (5 * 1024 * 1024 + 1)))
    assert huge.status_code == 422
    assert storage.files == {}


async def test_uploads_need_storage_set_up(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    """Without the R2 settings, uploading says so; removing still works."""
    app.dependency_overrides[configured_storage] = lambda: None
    app.dependency_overrides[get_storage] = _unconfigured
    try:
        await make_user("ann@example.com")
        await login(client, "ann@example.com")
        response = await client.put("/v1/users/me/image", **upload(image_bytes()))
        assert response.status_code == 503
        assert (await client.delete("/v1/users/me/image")).status_code == 200
    finally:
        app.dependency_overrides.pop(configured_storage, None)
        app.dependency_overrides.pop(get_storage, None)


def _unconfigured() -> FileStorage:
    raise AppError(503, "Image uploads aren't set up on this server yet.")
