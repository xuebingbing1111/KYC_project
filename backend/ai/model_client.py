"""
model_client.py
统一管理 DeepSeek 模型连接、文本提取和 JSON 解析。

项目中所有节点都从这里获取同一个模型实例，
避免每个节点重复创建 ChatOpenAI。
"""

import json
import os
import re
from typing import Any
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI


# 读取项目根目录下的 .env 文件
load_dotenv()

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.getenv(
    "DEEPSEEK_BASE_URL",
    "https://api.deepseek.com"
)

# 全项目共享的模型客户端，采用惰性单例：
# 导入本模块不校验 Key、不建连接；只有真正调用模型时才创建。
# temperature 控制生成内容的随机性；
# timeout 设置单次请求超时时间；
# max_retries 设置网络请求失败后的重试次数。
_llm = None


def get_llm():
    """返回共享的 ChatOpenAI 实例；缺少 API Key 时才在这里报错。"""
    global _llm
    if _llm is None:
        api_key = os.getenv("DEEPSEEK_API_KEY") or DEEPSEEK_API_KEY
        if not api_key:
            raise ValueError(
                "没有找到 DEEPSEEK_API_KEY。"
                "请在 .env 中配置 API Key（格式见 .env.example）。"
            )
        _llm = ChatOpenAI(
            model=DEEPSEEK_MODEL,
            base_url=DEEPSEEK_BASE_URL,
            api_key=api_key,
            temperature=0.7,
            max_tokens=4000,
            timeout=120,
            max_retries=2,
        )
    return _llm


def get_response_text(response: Any) -> str:
    """
    将 LangChain AIMessage.content 统一转换为普通字符串。

    兼容：
    1. content 本身就是字符串；
    2. content 是多模态内容块列表，其中包含文本块。
    """
    content = response.content

    if isinstance(content, str):
        return content.strip()

    if isinstance(content, list):
        text_parts = []

        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                text_parts.append(item.get("text", ""))

        return "\n".join(text_parts).strip()

    return str(content).strip()


def _extract_json_text(content: str) -> str:
    """
    从模型输出中提取 JSON 文本。

    模型有时会返回：
        ```json
        {"key": "value"}
        ```

    也可能在 JSON 前后附带解释文字。
    这里先移除 Markdown 代码围栏，再尝试提取 JSON 对象。
    """
    content = content.strip()

    # 去除 Markdown 代码围栏
    content = re.sub(
        r"^\s*```(?:json)?\s*",
        "",
        content,
        flags=re.IGNORECASE
    )
    content = re.sub(r"\s*```\s*$", "", content)

    # 如果整个内容不是合法 JSON，尝试定位第一个 JSON 对象。
    # 使用括号深度定位，避免简单贪婪正则误截取多个对象。
    start = content.find("{")
    if start == -1:
        raise ValueError(f"模型没有返回 JSON 对象：\n{content[:1000]}")

    depth = 0
    in_string = False
    escaped = False

    for index in range(start, len(content)):
        char = content[index]

        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1

            if depth == 0:
                return content[start:index + 1]

    raise ValueError(f"模型返回的 JSON 不完整：\n{content[:1000]}")


def invoke_text(messages) -> str:
    """
    调用 DeepSeek，返回纯文本。

    messages 可以是 LangChain 标准消息列表，
    也可以是符合 ChatOpenAI.invoke() 要求的消息输入。
    """
    response = get_llm().invoke(messages)
    content = get_response_text(response)

    if not content:
        raise ValueError("DeepSeek 返回了空内容。")

    return content


def invoke_json(messages) -> dict:
    """
    调用 DeepSeek，并将模型输出解析为 Python 字典。

    注意：
    Prompt 中要求模型返回 JSON，并不代表模型一定遵循。
    因此必须在 Python 端进行 JSON 解析和结构校验。
    """
    content = invoke_text(messages)
    json_text = _extract_json_text(content)

    try:
        result = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"DeepSeek 返回的内容不是合法 JSON：\n{json_text[:1500]}"
        ) from exc

    if not isinstance(result, dict):
        raise ValueError("模型返回的 JSON 顶层必须是对象。")

    return result
