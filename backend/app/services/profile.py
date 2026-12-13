"""Validated local author identity and canonical avatar storage."""
import base64
import binascii
import json
import re
import warnings
from io import BytesIO

from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from backend.app.services.audit import record_event

DEFAULT_PROFILE = {"nickname": "林深", "avatar_url": None, "revision": 1}
MAX_AVATAR_BYTES = 2 * 1024 * 1024


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nickname: str = Field(min_length=1, max_length=30)
    avatar_data_url: str | None = Field(default=None, max_length=2_800_000)
    revision: int = Field(ge=1)

    @field_validator("nickname")
    @classmethod
    def clean_nickname(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(char) < 32 for char in value):
            raise ValueError("昵称须为 1–30 个可见字符。")
        return value


def normalize_avatar(data_url: str | None) -> str | None:
    if data_url is None:
        return None
    match = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)", data_url)
    if not match:
        raise HTTPException(422, "请选择 PNG、JPEG 或 WebP 图片。")
    try:
        raw = base64.b64decode(match[2], validate=True)
        if len(raw) > MAX_AVATAR_BYTES:
            raise HTTPException(413, "头像大小不能超过 2 MB。")
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as image:
                if image.format not in {"PNG", "JPEG", "WEBP"}:
                    raise ValueError("unsupported format")
                if image.width * image.height > 12_000_000:
                    raise ValueError("image too large")
                image.load()
                avatar = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGBA"), (256, 256), method=Image.Resampling.LANCZOS)
                output = BytesIO()
                avatar.save(output, format="WEBP", quality=90)
        return "data:image/webp;base64," + base64.b64encode(output.getvalue()).decode("ascii")
    except (ValueError, binascii.Error, OSError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise HTTPException(422, "图片无法读取，或分辨率超过 1200 万像素。") from error


def read_profile(connection) -> dict:
    row = connection.execute("SELECT value FROM settings WHERE key='author_profile'").fetchone()
    return json.loads(row["value"]) if row else dict(DEFAULT_PROFILE)


def update_profile(connection, payload: ProfileUpdate) -> dict:
    avatar = normalize_avatar(payload.avatar_data_url)
    connection.execute("BEGIN IMMEDIATE")
    current = read_profile(connection)
    if current["revision"] != payload.revision:
        raise HTTPException(409, "作者资料已在其他窗口更新，请刷新后重试。")
    result = {"nickname": payload.nickname, "avatar_url": avatar, "revision": current["revision"] + 1}
    connection.execute("INSERT INTO settings(key,value) VALUES ('author_profile',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(result, ensure_ascii=False),))
    record_event(connection, "profile.updated", "profile", "author", {"revision": result["revision"]})
    return result
