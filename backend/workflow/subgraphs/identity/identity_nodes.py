'''
身份核验子图节点（M6 微任务 3，对应 06 详设 §5.1 与 M6-T02）

六个节点是**串行流水线**，各自只做一件事：
规范化 → 字段校验 → 有效期 → 一致性 → 调模拟服务 → 汇总结论。

三条不可违背的规则：
1. **结论以模拟服务为准，本地规则只能「往保守方向修正」**：服务给 PASS 但本地发现
   字段不全 / 证件过期 / 姓名不一致时降级为 REVIEW 或 FAIL；服务给 FAIL / REVIEW /
   UNAVAILABLE 时一律照抄，**永不升级成 PASS**（KYC-005）。
2. **不读库不写库**：子图是纯函数，落库由父图节点负责（PLAN_M6 边界 3）。
3. **证据只放布尔与掩码值**：`evidence` 里不出现姓名原文与完整证件号。

说明：OCR 识别成功仅表示提取成功，不代表证件真实；本子图的 PASS 也只是
「教学模拟的服务结论 + 本地规则校验通过」，不是真实身份证明。
'''
import re
from datetime import date
from typing import Any

from backend import config
from backend.integrations import mock_identity_api
from backend.utils import resilience
from backend.workflow.constants import SUBGRAPH_RULE_SOURCE, TEACHING_INPUT_SOURCE
from backend.workflow.subgraphs.identity.identity_routers import decide_identity_status
from backend.workflow.subgraphs.identity.identity_state import IdentitySubState

# 模拟服务要求的必需字段（与 mock_identity_api 的同口径，改这里要同步那边）。
REQUIRED_KEYS = ("name", "doc_name", "id_number_masked")


def _clean(value: Any) -> str:
    """
    去掉字符串里的空白（含全角空格），其余内容原样保留。

    只做「去空白」这种不改变语义的规范化：大小写和字符本身不动，
    避免因为过度清洗把不同的人判成同一个人。
    """
    return re.sub(r"\s+", "", str(value)) if value not in (None, "") else ""


def normalize_identity(state: IdentitySubState) -> dict:
    """
    ① 标准化身份节点。

    处理逻辑：统一姓名的空白格式，把「是否过期」布尔化，整理成子图统一结构；
    输出：`normalized_identity`。**不做任何结论判断**。
    """
    info = state.get("extracted_information") or {}
    normalized = {
        "name": _clean(info.get("full_name")),
        "doc_name": _clean(info.get("doc_name")),
        "id_number_masked": info.get("id_number_masked"),
        # 教学项目无 OCR：`doc_expired` 由父图传入（推定值），这里只做布尔化。
        "doc_expired": bool(info.get("doc_expired")),
    }
    return {
        "normalized_identity": normalized,
        "processing_logs": ["身份字段已规范化"],
    }


def validate_id_fields(state: IdentitySubState) -> dict:
    """
    ② 校验身份字段节点。

    处理逻辑：检查必需字段（姓名 / 证件姓名 / 掩码证件号）是否齐全；
    输出：`field_validation`（含缺失清单与规则来源）。
    字段缺失时最终状态只能是 REVIEW——没有数据不等于「通过」。
    """
    normalized = state.get("normalized_identity") or {}
    missing = [key for key in REQUIRED_KEYS if not normalized.get(key)]
    return {
        "field_validation": {
            "complete": not missing,
            "missing": missing,
            "source": SUBGRAPH_RULE_SOURCE,
        },
        "processing_logs": [f"身份字段校验：缺失 {len(missing)} 项"],
    }


def check_expiration(state: IdentitySubState) -> dict:
    """
    ③ 校验证件有效期节点。

    处理逻辑：比较证件有效期与业务日期（教学项目用父图传入的推定标记）；
    输出：`expiration_status`，并用 `TEACHING_PLACEHOLDER` 标注输入来源，
    避免把推定值误读为真实核验证据。
    """
    normalized = state.get("normalized_identity") or {}
    return {
        "expiration_status": {
            "expired": bool(normalized.get("doc_expired")),
            "business_date": date.today().isoformat(),
            "source": TEACHING_INPUT_SOURCE,
        },
        "processing_logs": ["证件有效期检查完成"],
    }


def compare_application(state: IdentitySubState) -> dict:
    """
    ④ 对比申请信息与提取信息节点。

    处理逻辑：比较申请姓名与证件姓名是否一致（任一侧为空都不算一致）；
    输出：`consistency_result`。一致性判定只产出布尔与原因，不给结论。
    """
    normalized = state.get("normalized_identity") or {}
    name = normalized.get("name") or ""
    doc_name = normalized.get("doc_name") or ""
    # 任一侧为空都不算一致（缺失由 ② 判 REVIEW，这里保持同一套安全侧默认）。
    consistent = bool(name and doc_name and name == doc_name)
    return {
        "consistency_result": {
            "name_consistent": consistent,
            "reason": "姓名一致" if consistent else "姓名不一致或缺失",
            "source": SUBGRAPH_RULE_SOURCE,
        },
        "processing_logs": [f"申请与证件姓名一致性：{consistent}"],
    }


def mock_identity_verify(state: IdentitySubState) -> dict:
    """
    ⑤ 模拟身份服务节点。

    处理逻辑：只把最小必要字段交给 `mock_identity_api.verify_identity`；
    输出：`provider_result`。它的 `status` 是最终结论的基准，
    后续汇总节点不得把它翻成 PASS（服务不可用绝不等于通过）。
    """
    normalized = state.get("normalized_identity") or {}
    subject = {
        "name": normalized.get("name"),
        "doc_name": normalized.get("doc_name"),
        "id_number_masked": normalized.get("id_number_masked"),
        "doc_expired": bool(normalized.get("doc_expired")),
    }
    # 外部调用必须带时间预算（M8）：核验是只读操作，允许有限重试；
    # 超时或重试耗尽一律降级 UNAVAILABLE + force_manual，绝不 PASS（KYC-005）。
    retries = max(0, int(getattr(config, "EXTERNAL_CALL_MAX_ATTEMPTS", 2)) - 1)
    try:
        result = resilience.call_with_timeout(
            lambda: mock_identity_api.verify_identity(
                subject, latency_seconds=config.MOCK_LATENCY_SECONDS),
            label="identity", retries=retries)
    except resilience.ExternalCallError as exc:
        result = {
            "status": "UNAVAILABLE",
            "provider": mock_identity_api.PROVIDER,
            "reason": f"身份服务不可用：{exc}",
            "force_manual": True,
            "evidence": {"error": type(exc).__name__},
        }
    return {
        "provider_result": result,
        "processing_logs": [f"模拟身份服务返回 {result.get('status')}"],
    }


def generate_identity_result(state: IdentitySubState) -> dict:
    """
    ⑥ 生成最终身份结果节点。

    处理逻辑：本地三步规则 + 服务结论 → `decide_identity_status` 合成最终状态；
    输出：`identity_result`（含脱敏证据、子步骤摘要、输入来源）与 `identity_status`。
    服务结论被本地规则改写时记 `downgraded_from`，便于审核员追溯。
    """
    provider = state.get("provider_result") or {}
    validation = state.get("field_validation") or {}
    expiration = state.get("expiration_status") or {}
    consistency = state.get("consistency_result") or {}
    info = state.get("extracted_information") or {}

    status = decide_identity_status(
        provider_status=provider.get("status"),
        field_validation=validation,
        expiration_status=expiration,
        consistency_result=consistency,
    )

    # 证据合并：以服务给的布尔为准（父图的风险因素翻译依赖 fields_complete /
    # doc_expired / name_consistent），再附加本地子步骤摘要与输入来源。
    evidence = {
        **(provider.get("evidence") or {}),
        "sub_steps": {
            "field_validation": validation.get("complete"),
            "expiration_checked": True,
            "name_consistent": consistency.get("name_consistent"),
        },
        "input_source": info.get("input_source"),
        "rule_source": SUBGRAPH_RULE_SOURCE,
    }
    result = {
        **provider,
        "status": status,
        # PASS 之外的一律 force_manual，父图路由据此转人工。
        "force_manual": status != "PASS",
        "evidence": evidence,
    }
    if status != provider.get("status"):
        # 记录「本地规则把服务结论往保守方向修正」这件事，方便追溯。
        result["downgraded_from"] = provider.get("status")

    return {
        "identity_result": result,
        "identity_status": status,
        "processing_logs": [f"身份核验结论 {status}"],
    }
