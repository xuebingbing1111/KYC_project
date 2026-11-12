'''
教学模拟证件检验服务（M11 / DESIGN V1.0.7）

职责：判断上传的文件字节是否为项目内置的**虚构教学样张**，并校验
声明的 doc_type 与样张类型是否匹配。命中才允许 `ACCEPTED`，
其余一律 `NEEDS_REVIEW`（转人工核验 / 退回补件）。

设计边界（DESIGN.md §10、§0.3 裁决 4）：
- **不是 OCR，也不是证件真伪鉴定**：不解析图片正文、不接任何真实证件 /
  核验 / 公安 / 大模型服务；判定依据是确定性 SHA-256 比对，结果可复现。
- **零新依赖、零 schema 变更**：登记表是随代码提交的 JSON，样张字节由
  `scripts/gen_teaching_samples.py` 用标准库生成；不新增表、不新增列。
- **绝不默认 PASS**：登记表损坏、IO 异常等任何服务问题都返回
  `NEEDS_REVIEW + force_manual`，把硬约束 6 从「服务故障」延伸到「内容域」。
- 全部字段虚构并标注「教学模拟」；证件号只以掩码形式出现。
'''
from __future__ import annotations

import hashlib
import json
from pathlib import Path

# 识别通过 / 需人工复核两种结论；字符串同时写进 kyc_document.review_status。
ACCEPTED = "ACCEPTED"
NEEDS_REVIEW = "NEEDS_REVIEW"

# 样张与登记表都放在 integrations/data 下，随代码一起分发。
DATA_DIR = Path(__file__).resolve().parent / "data"
SAMPLE_DIR = DATA_DIR / "teaching_id_samples"
REGISTRY_PATH = DATA_DIR / "teaching_samples.json"

# 工作流字段来源标记：用于区分「样张提取」与 M5 的「教学推定输入」。
INPUT_SOURCE_SAMPLE = "M11_TEACHING_SAMPLE"


def load_registry() -> dict:
    """
    读取样张登记表。

    每次调用都重新读文件（登记表很小，且便于测试注入故障）；
    读取失败由 `inspect_upload` 统一降级，不在这里吞异常。
    """
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def list_samples() -> list[dict]:
    """返回全部教学样张登记项（供脚本、测试与前端说明使用）。"""
    return list(load_registry()["samples"])


def inspect_upload(content: bytes, doc_type: str) -> dict:
    """
    检验一份上传内容，返回结构化结论。

    参数：
        content  —— 上传文件的原始字节（已通过 file_handler 的格式四件套校验）；
        doc_type —— 客户端声明的资料类型（ID_FRONT / ID_BACK / ADDRESS_PROOF）。

    返回：
        {status, sample_id, reason, force_manual}；`status` 只能是
        ACCEPTED 或 NEEDS_REVIEW。**任何异常路径都不会返回 ACCEPTED**。
    """
    try:
        registry = load_registry()
        digest = hashlib.sha256(content).hexdigest()
        row = next((s for s in registry["samples"] if s["sha256"] == digest), None)
    except Exception as exc:  # noqa: BLE001 —— 服务异常必须降级，不能向外抛导致误判
        # 登记表损坏 / IO 故障 / 结构异常：一律按「服务不可用」处理，
        # 与身份、名单 mock 的降级原则保持一致（绝不默认 PASS）。
        return {
            "status": NEEDS_REVIEW,
            "sample_id": None,
            "reason": f"教学模拟检验服务不可用，已转人工核验：{type(exc).__name__}",
            "force_manual": True,
        }

    if row is None:
        return {
            "status": NEEDS_REVIEW,
            "sample_id": None,
            "reason": "未识别为教学模拟证件样张，请下载并使用教学样张后重新上传",
            "force_manual": True,
        }

    # 类型错配同样不算通过：堵住「拿正面样张贴成反面」的绕法。
    if row["doc_type"] != doc_type:
        return {
            "status": NEEDS_REVIEW,
            "sample_id": row["sample_id"],
            "reason": f"资料类型与样张不匹配（样张为 {row['doc_type']}，声明为 {doc_type}）",
            "force_manual": True,
        }

    return {
        "status": ACCEPTED,
        "sample_id": row["sample_id"],
        "reason": f"命中教学模拟样张：{row['label']}",
        "force_manual": False,
    }


def fields_for_hash(file_hash: str | None) -> dict | None:
    """
    按资料行的 file_hash 取出样张的虚构字段，供 `extract_documents` 注入。

    返回字段含 doc_name_mode / doc_name_override / id_number_masked /
    doc_expired / input_source；查不到返回 None，调用方回退到 M5 教学推定输入。
    """
    if not file_hash:
        return None
    try:
        row = next((s for s in load_registry()["samples"]
                    if s["sha256"] == file_hash), None)
    except Exception:  # noqa: BLE001 —— 登记表不可用时不注入，走既有推定口径
        return None
    if row is None:
        return None
    fields = dict(row["fields"])
    fields["input_source"] = INPUT_SOURCE_SAMPLE
    fields["sample_id"] = row["sample_id"]
    return fields
