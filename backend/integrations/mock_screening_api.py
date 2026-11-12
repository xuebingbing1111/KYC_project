'''
模拟筛查接口
（M4 微任务 8 / 11 / 12 / 16，对应 M4-T05、T07、T10、T11；M6 微任务 2 抽出公开函数供名单子图复用）

教学模拟：只读 backend/integrations/data/mock_list_v1.json 里的虚构名单，
不连接任何真实名单或监管数据。状态按 DESIGN.md §5.1：
NO_MATCH / POSSIBLE_MATCH / UNAVAILABLE。
KYC-006：疑似匹配绝不自动认定命中，只作为风险因素进入人工复核。

M6 的结构调整（**行为不变**）：把「读名单 / 标准化 / 候选匹配」三步抽成公开函数，
名单子图的 5 个节点各自调用其中一步，避免子图与适配器维护两份相似度逻辑而漂移；
`screen_name` 仍是唯一的对外结论入口，阈值、排序、截断规则原样保留。
'''
import difflib
import json
import re
import time
from pathlib import Path

from backend import config

LIST_PATH = Path(__file__).resolve().parent / "data" / "mock_list_v1.json"
PROVIDER = "mock-screening-v1.0"
SIMILARITY_THRESHOLD = 0.6   # 教学阈值，仅用于演示，不代表真实匹配标准
MAX_CANDIDATES = 3


def _mode(fail_mode: str | None) -> str:
    """解析故障模式：显式入参优先，否则读全局开关（每次调用重新读取）。"""
    return (fail_mode or getattr(config, "MOCK_FAIL_MODE", "NONE") or "NONE").upper()


def load_list() -> dict:
    """
    读取虚构名单及其版本/免责声明（名单子图 `load_mock_list` 节点使用）。

    文件不存在时直接报错，**不静默当成「无匹配」**——把配置事故伪装成 NO_MATCH
    等于默认放行，这是本项目明令禁止的降级方向。
    """
    with LIST_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def normalize_name(name: str) -> str:
    """姓名标准化：去空白与标点、统一小写，便于做教学用字符相似度比较。"""
    return re.sub(r"[\s\W_]+", "", str(name)).lower()


def similarity(left: str, right: str) -> float:
    """用标准库计算字符序列相似度，返回 0-1 的浮点数（教学用，不代表真实匹配算法）。"""
    return difflib.SequenceMatcher(None, left, right).ratio()


def match_candidates(normalized_name: str, candidates: list[dict],
                     threshold: float = SIMILARITY_THRESHOLD,
                     limit: int = MAX_CANDIDATES) -> list[dict]:
    """
    在候选池里按相似度筛出疑似候选（名单子图 `match_candidates` 节点使用）。

    参数：已标准化的待查姓名、候选池（名单原始行）、阈值与条数上限；
    返回：按相似度降序、最多 `limit` 条的候选明细，每条都带「教学模拟」声明，
    防止被误读为真实命中。**只做候选排序，不产出任何「命中/拒绝」结论。**
    """
    matched: list[dict] = []
    for row in candidates:
        score = similarity(normalized_name, normalize_name(row["candidate_name"]))
        if score >= threshold:
            matched.append({
                "candidate_ref": row["candidate_ref"],
                "candidate_name": row["candidate_name"],
                "similarity": round(score, 4),
                # 候选自带的原因 + 醒目教学声明，避免被误读为真实命中。
                "reason": f"{row.get('reason', '姓名相似')}（教学模拟，不构成命中）",
            })
    matched.sort(key=lambda item: item["similarity"], reverse=True)
    return matched[:limit]


def screen_name(name: str, fail_mode: str | None = None,
                latency_seconds: float = 0.0) -> dict:
    """
    对姓名做虚构名单候选匹配，返回状态、候选明细与名单数据版本。

    结果每次都带 `list_version`（M4-T10），供 M7 审核页展示数据版本；
    POSSIBLE_MATCH 与 UNAVAILABLE 都置 `force_manual=True`，
    且服务不可用时绝不返回 NO_MATCH（绝不默认放行）。

    `latency_seconds`（M8 新增，默认 0）用于制造真实慢响应，让超时控制可被实测。
    """
    if latency_seconds > 0:
        time.sleep(latency_seconds)

    data = load_list()
    version = data["version"]

    mode = _mode(fail_mode)
    if mode in ("TIMEOUT", "UNAVAILABLE"):
        return {
            "status": "UNAVAILABLE",
            "provider": PROVIDER,
            "list_version": version,
            "candidates": [],
            "reason": "模拟名单服务超时或不可用（教学注入）",
            "force_manual": True,
            "conclusion": "NEEDS_MANUAL_REVIEW",
        }

    candidates = match_candidates(normalize_name(name), data["candidates"])
    matched = bool(candidates)
    return {
        "status": "POSSIBLE_MATCH" if matched else "NO_MATCH",
        "provider": PROVIDER,
        "list_version": version,
        "candidates": candidates,
        "reason": ("发现疑似相似候选，需人工复核" if matched
                   else "未发现达到教学阈值的候选"),
        "force_manual": matched,
        "conclusion": "NEEDS_MANUAL_REVIEW" if matched else "NO_MATCH",
    }
