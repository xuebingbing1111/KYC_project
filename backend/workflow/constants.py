'''
工作流公共常量（M6 微任务 2，对应 PLAN_M6.md 微任务 5 的「同一常量口径」要求）

为什么单独放一个模块：`PURPOSE_MIN_LENGTH` 同时被父图节点（`workflow/nodes.py`
的 `_build_factor_flags`）与画像子图（`subgraphs/profile/profile_nodes.py`）使用。
如果子图直接 `from backend.workflow.nodes import PURPOSE_MIN_LENGTH`，就会形成
「nodes → subgraphs → nodes」的循环导入；抽到中立模块后两边都只依赖它，依赖方向单向。

这里的值本身**不是评分权重**，只是「用途描述是否算完整」的文本长度阈值；
真正的加减分只发生在 `services/rules/risk_rules.py`（不得在此处扩散评分逻辑）。
'''

# 用途描述少于该字符数视为「不完整」，触发风险因素 PURPOSE_INCOMPLETE（DESIGN §9.2）。
PURPOSE_MIN_LENGTH = 10

# 教学项目的输入来源标记：没有 OCR，证件号掩码与有效期是推定值。
# 它只说明「输入从哪来」，不代表任何核验结论；结论仍由 M4 模拟服务与子图规则给出。
TEACHING_INPUT_SOURCE = "M5_TEACHING_PLACEHOLDER"

# 子图内部步骤产出的证据来源标记，便于审核页区分「服务结论」与「本地规则结论」。
SUBGRAPH_RULE_SOURCE = "subgraph-rule-v1.0"
