'''
风险规则模块：确定性计算教学风险分数（M4 微任务 2 / 3，对应 M4-T02、T03）。

硬约束（DESIGN.md §9.1 / §9.2）：
- 大模型绝不参与评分，评分也不得散落在 LangGraph 节点或前端；
- 本模块是纯函数：不 import 图框架、模型客户端、ORM、Web 框架，不读环境变量、不做 I/O；
- 分值表照 §9.2，规则版本随每次评估返回，因素明细可逐条解释。

教学示例分值不代表任何金融机构的真实风险标准，全部输入均为虚构数据。
'''
from typing import NamedTuple

# 规则版本随评估结果落库，M7 审核页据此展示「按哪一版规则算的分」。
RULE_VERSION = "risk-rules-v1.0"

# DESIGN.md §9.2 的分值表；新增因素必须同时改这里、加单测、升版本号。
FACTOR_SCORES = {
    "IDENTITY_FAIL": 40,
    "IDENTITY_REVIEW_OR_UNAVAILABLE": 25,
    "SCREENING_POSSIBLE_MATCH": 30,
    "NAME_MISMATCH": 20,
    "DOC_EXPIRED": 25,
    "PURPOSE_INCOMPLETE": 18,
    "INFO_CONTRADICTION": 15,
}

# 因素解释文案：审核详情页逐条展示，避免只有分数没有依据。
FACTOR_REASONS = {
    "IDENTITY_FAIL": "身份核验失败",
    "IDENTITY_REVIEW_OR_UNAVAILABLE": "身份核验需复核或服务不可用，强制人工",
    "SCREENING_POSSIBLE_MATCH": "名单疑似匹配（教学模拟，不构成命中）",
    "NAME_MISMATCH": "申请姓名与证件姓名不一致",
    "DOC_EXPIRED": "证件已过期",
    "PURPOSE_INCOMPLETE": "开户用途描述不完整",
    "INFO_CONTRADICTION": "客户信息存在明显矛盾",
}

# 身份 REVIEW / UNAVAILABLE 必须强制人工，不能因总分低而自动放行。
FORCE_MANUAL_FACTORS = {"IDENTITY_REVIEW_OR_UNAVAILABLE"}

STACK_THRESHOLD = 3          # 达到该数量触发叠加奖励
STACK_BONUS = 30             # §9.2：风险因素 ≥3 项叠加 +30
MAX_SCORE = 100              # 分数封顶


class RiskResult(NamedTuple):
    """
    评估结果：既可像元组一样解包（对齐 PLAN.md 的 4 值返回），也可按字段名访问。

    score: 0-100 的整数分数；level: LOW / MEDIUM / HIGH；
    factors_detail: 每条含 code / score / reason / force_manual；
    rule_version: 本次使用的规则版本。
    """

    score: int
    level: str
    factors_detail: list
    rule_version: str


def classify(score: int) -> str:
    """
    按教学阈值把分数映射为等级：LOW 0-29、MEDIUM 30-69、HIGH 70-100。

    独立成纯函数，让 29/30、69/70 四个边界可以直接单测，
    不必为凑出边界分数而编造一组不真实的风险因素。
    """
    score = max(0, min(score, MAX_SCORE))
    if score <= 29:
        return "LOW"
    if score <= 69:
        return "MEDIUM"
    return "HIGH"


def assess(factors: dict) -> RiskResult:
    """
    按 §9.2 分值表确定性累加分数，返回分数、等级、因素明细与规则版本。

    factors 是「因素编码 → 是否触发」的字典；只有 truthy 的因素计分。
    未知因素不静默忽略：记一条 0 分明细并强制人工，避免新风险被当成零风险。
    同输入必同输出，方便 M4 单测与 M8 对账复算。
    """
    detail = []
    subtotal = 0
    counted = 0

    for code, triggered in factors.items():
        if not triggered:
            continue
        if code not in FACTOR_SCORES:
            # 安全侧处理：未知因素不擅自给分，但必须留下痕迹并交人工判断。
            detail.append({
                "code": "UNKNOWN_FACTOR",
                "score": 0,
                "reason": f"未知风险因素 {code}，未计分，需人工确认",
                "force_manual": True,
            })
            continue

        points = FACTOR_SCORES[code]
        subtotal += points
        counted += 1
        detail.append({
            "code": code,
            "score": points,
            "reason": FACTOR_REASONS[code],
            "force_manual": code in FORCE_MANUAL_FACTORS,
        })

    if counted >= STACK_THRESHOLD:
        # 多因素叠加是独立加分项（KYC-007），不计入 counted 以免递归触发。
        subtotal += STACK_BONUS
        detail.append({
            "code": "STACK_BONUS_3_PLUS",
            "score": STACK_BONUS,
            "reason": f"风险因素达 {counted} 项，叠加奖励",
            "force_manual": False,
        })

    score = min(subtotal, MAX_SCORE)
    return RiskResult(score=score, level=classify(score),
                      factors_detail=detail, rule_version=RULE_VERSION)
