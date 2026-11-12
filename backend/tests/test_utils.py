'''
M2 文件校验与日志脱敏测试

对应 PLAN_M2.md 微任务 9 / 11（M2-T06、M2-T07），
也是 KYC-019 / KYC-020 的前置能力。
'''
import pytest
from backend.utils import file_handler, logger

JPG = b"\xff\xd8\xff\xe0" + b"0" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100
PDF = b"%PDF-1.7\n" + b"0" * 100


def test_reject_unknown_extension():
    """验证不在白名单内的扩展名被拒。"""
    with pytest.raises(ValueError):
        file_handler.validate_upload("malware.exe", b"MZ" + b"0" * 100)


def test_reject_oversize_file():
    """验证超过 MAX_UPLOAD_BYTES 的文件被拒。"""
    big = JPG + b"0" * (file_handler.MAX_UPLOAD_BYTES + 1)
    with pytest.raises(ValueError):
        file_handler.validate_upload("big.jpg", big)


def test_reject_wrong_magic_bytes():
    """验证扩展名与文件头不符时被拒。"""
    with pytest.raises(ValueError):
        file_handler.validate_upload("fake.png", b"not-a-png" + b"0" * 100)


def test_reject_wrong_mime():
    """验证声明的非白名单 MIME 类型被拒。"""
    with pytest.raises(ValueError):
        file_handler.validate_upload("photo.jpg", JPG, declared_mime="application/octet-stream")


@pytest.mark.parametrize("name,content,mime", [
    ("id_front.jpg", JPG, "image/jpeg"),
    ("id_back.png", PNG, "image/png"),
    ("proof.pdf", PDF, "application/pdf"),
])
def test_valid_files_get_random_storage_name(name, content, mime):
    """验证三类合法文件通过校验并得到不含原名的随机存储名。"""
    key = file_handler.validate_upload(name, content, mime)
    assert key.lower().endswith("." + name.rsplit(".", 1)[-1].lower())
    assert name not in key  # 服务端生成，不信任客户端文件名


def test_storage_names_are_unique():
    """验证两次上传生成的存储名不重复。"""
    a = file_handler.validate_upload("a.jpg", JPG, "image/jpeg")
    b = file_handler.validate_upload("a.jpg", JPG, "image/jpeg")
    assert a != b


def test_save_upload_writes_file(tmp_path):
    """验证 save_upload 把内容写入指定目录且字节一致。"""
    key = file_handler.save_upload(JPG, "id_front.jpg", "image/jpeg", storage_dir=str(tmp_path))
    assert (tmp_path / key).read_bytes() == JPG


def test_mask_phone_number():
    """验证完整手机号不会出现在脱敏后的日志文本。"""
    text = "客户手机 13812345678 已登记"
    masked = logger.mask_sensitive(text)
    assert "13812345678" not in masked


def test_mask_id_number():
    """验证 18 位证件号不会出现在脱敏后的日志文本。"""
    text = "证件号 110101199001011234"
    masked = logger.mask_sensitive(text)
    assert "110101199001011234" not in masked


def test_mask_api_key():
    """验证 sk- 开头的密钥不会出现在脱敏后的日志文本。"""
    text = "DEEPSEEK_API_KEY=sk-abcdefghijklmnop123456"
    masked = logger.mask_sensitive(text)
    assert "sk-abcdefghijklmnop123456" not in masked


def test_get_logger_works():
    """验证 get_logger 返回可用的 logger 实例。"""
    log = logger.get_logger("kyc.test")
    assert log is not None
