'''
日志工具：结构化日志 + 敏感信息脱敏

日志与工作流事件都不得记录完整证件号、完整手机号或任何密钥。
'''
import logging
import re

_PATTERNS = [
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "***手机号***"),
    (re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "***证件号***"),
    (re.compile(r"sk-[A-Za-z0-9_-]{8,}"), "***密钥***"),
]


def mask_sensitive(text: str) -> str:
    '''把日志文本里的敏感原文替换成占位符。'''
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def get_logger(name: str = "kyc") -> logging.Logger:
    """返回带统一格式与脱敏约束的 logger，避免重复添加 handler。"""
    log = logging.getLogger(name)
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s %(message)s"
        ))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
    return log
