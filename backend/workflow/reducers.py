'''
工作流 Reducer（M5 微任务 3，对应 M5-T03）

LangGraph 的 State 字段若被多个节点（尤其 M6 的并行 worker）写入，
必须声明 reducer 做合并，否则后写会直接覆盖先写。

本模块只提供 `append_list`，语义就是「列表拼接」：
- `parallel_results` / `review_history` / `processing_logs` / `error_messages`
  四个字段共用它，追加而不丢失；
- 它不修改入参，返回新列表，避免调用方被隐式副作用影响；
- 单值字段（risk_score / final_decision / account_status）**不能**用 reducer，
  只能由一个节点写，防止并行覆盖结论（DESIGN §6.2、06 §6）。
'''
from operator import add

# 直接复用 operator.add：对 list 是拼接，且是纯函数（不修改入参）。
append_list = add
