'''
文件处理工具：上传校验与安全存储

教学模拟项目：白名单类型、扩展名 + MIME + 文件头 + 大小四重校验，
存储名由服务端随机生成，不信任客户端文件名。
'''
import os
import uuid
from pathlib import Path

from backend import config

MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))

_MAGIC = {
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".pdf": b"%PDF",
}
_ALLOWED_MIME = {"image/jpeg", "image/png", "application/pdf"}


def validate_upload(filename: str, content: bytes, declared_mime: str | None = None) -> str:
    '''校验上传内容，返回服务端生成的随机存储名（不含原始文件名）。'''
    ext = Path(filename).suffix.lower()
    if ext not in _MAGIC:
        raise ValueError(f"不允许的文件类型：{ext or 'unknown'}")
    if declared_mime and declared_mime not in _ALLOWED_MIME:
        raise ValueError(f"不允许的 MIME 类型：{declared_mime}")
    if not content or not content.startswith(_MAGIC[ext]):
        raise ValueError("文件内容与扩展名不符")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("文件超出大小限制")
    return f"{uuid.uuid4().hex}{ext}"


def save_upload(content: bytes, filename: str, declared_mime: str | None = None,
                storage_dir: str | None = None) -> str:
    '''校验后写入存储目录，返回存储名（元数据由业务层写入 MySQL）。'''
    key = validate_upload(filename, content, declared_mime)
    target = Path(storage_dir) if storage_dir else Path(config.STORAGE_DIR)
    target.mkdir(parents=True, exist_ok=True)
    (target / key).write_bytes(content)
    return key
