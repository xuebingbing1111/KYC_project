'''
测试申请服务
要做的：写测试——创建草稿返回唯一 application_id 且 status=DRAFT；
仅本人可见；
已提交后修改被拒；
重复提交返回既有结果；
列表分页。

（M3 微任务 1，RED 先行）本文件全部通过 TestClient 打真实 HTTP 接口验证行为，
使用 conftest.py 的 kyc_env 夹具：SQLite 内存库 + 依赖覆盖，不连 MySQL 业务库。
对应 DESIGN.md §5.1 状态编码、§5.2 状态迁移、§7.2 接口清单、§12 用例 KYC-014/015。
'''

BASE = "/api/kyc/applications"


def _payload(**override):
    """构造一份合法的虚构申请请求体，允许用例按需覆盖字段。"""
    data = {
        "full_name": "张伟（虚构）",
        "age": 30,
        "occupation": "软件工程师",
        "phone": "13800000000",
        "address": "虚构市虚构路 1 号",
        "account_type": "Ⅰ类账户",
        "purpose": "日常储蓄与工资代发",
    }
    data.update(override)
    return data


def _create(env, **override):
    """以客户 A 的身份创建一份草稿，返回响应对象。"""
    return env["client"].post(BASE, json=_payload(**override), headers=env["headers"])


def test_create_draft_returns_unique_id_and_draft_status(kyc_env):
    """验证创建草稿返回服务端生成的唯一 application_id 且初始状态为 DRAFT。"""
    first = _create(kyc_env)
    second = _create(kyc_env)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    a = first.json()["data"]
    b = second.json()["data"]
    assert a["application_id"] and b["application_id"]
    assert a["application_id"] != b["application_id"]
    assert a["status"] == "DRAFT" and b["status"] == "DRAFT"


def test_customer_id_ignores_request_body(kyc_env):
    """验证 customer_id 由 Token 映射得到，请求体伪造他人客户号不生效。"""
    created = _create(kyc_env, customer_id="C-B")
    assert created.status_code == 200
    app_id = created.json()["data"]["application_id"]
    detail = kyc_env["client"].get(f"{BASE}/{app_id}", headers=kyc_env["headers"])
    assert detail.status_code == 200
    assert detail.json()["data"]["customer_id"] == "C-A"


def test_create_rejects_invalid_payload(kyc_env):
    """验证缺必填字段、非法账户类型、超长姓名均被 Schema 拒绝（422）。"""
    body = _payload()
    body.pop("full_name")
    assert kyc_env["client"].post(BASE, json=body, headers=kyc_env["headers"]).status_code == 422

    assert kyc_env["client"].post(
        BASE, json=_payload(account_type="三类账户"), headers=kyc_env["headers"]
    ).status_code == 422

    assert kyc_env["client"].post(
        BASE, json=_payload(full_name="张" * 200), headers=kyc_env["headers"]
    ).status_code == 422


def test_list_only_returns_own_applications_and_paginates(kyc_env):
    """验证列表只返回本人申请，且 page/page_size 分页返回 total 与 items。"""
    for _ in range(3):
        assert _create(kyc_env).status_code == 200

    first = kyc_env["client"].get(BASE, params={"page": 1, "page_size": 2},
                                  headers=kyc_env["headers"])
    second = kyc_env["client"].get(BASE, params={"page": 2, "page_size": 2},
                                   headers=kyc_env["headers"])
    assert first.status_code == 200 and second.status_code == 200
    body = first.json()["data"]
    assert body["total"] == 3
    assert len(body["items"]) == 2
    assert len(second.json()["data"]["items"]) == 1
    # 另一位客户 B 的申请 APP-B 不应出现在客户 A 的列表中。
    assert all(item["application_id"] != "APP-B" for item in body["items"])


def test_owner_detail_ok_and_others_forbidden(kyc_env):
    """验证本人详情可读、他人申请返回 403（KYC-015 端到端）。"""
    app_id = _create(kyc_env).json()["data"]["application_id"]
    own = kyc_env["client"].get(f"{BASE}/{app_id}", headers=kyc_env["headers"])
    assert own.status_code == 200
    assert own.json()["data"]["application_id"] == app_id

    others = kyc_env["client"].get(
        f"{BASE}/{kyc_env['other_application_id']}", headers=kyc_env["headers"]
    )
    assert others.status_code == 403


def test_edit_draft_allowed_but_submitted_rejected(kyc_env):
    """验证草稿可编辑，提交后修改关键字段被拒（DESIGN.md §5.2）。"""
    app_id = _create(kyc_env).json()["data"]["application_id"]
    edited = kyc_env["client"].put(
        f"{BASE}/{app_id}", json={"purpose": "修改为教育储蓄"},
        headers=kyc_env["headers"],
    )
    assert edited.status_code == 200
    assert edited.json()["data"]["purpose"] == "修改为教育储蓄"

    submitted = kyc_env["client"].post(
        f"{BASE}/{app_id}/submit", headers=kyc_env["headers"]
    )
    assert submitted.status_code == 200
    denied = kyc_env["client"].put(
        f"{BASE}/{app_id}", json={"purpose": "提交后还想改"},
        headers=kyc_env["headers"],
    )
    assert denied.status_code in (400, 409)


def test_submit_is_idempotent_and_marks_submitted_at(kyc_env):
    """验证重复提交幂等：不新增申请、状态一致、submitted_at 只写一次。"""
    app_id = _create(kyc_env).json()["data"]["application_id"]
    first = kyc_env["client"].post(f"{BASE}/{app_id}/submit", headers=kyc_env["headers"])
    second = kyc_env["client"].post(f"{BASE}/{app_id}/submit", headers=kyc_env["headers"])
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["data"]["status"] == "SUBMITTED"
    assert second.json()["data"]["status"] == "SUBMITTED"
    assert first.json()["data"]["submitted_at"]
    assert second.json()["data"]["submitted_at"] == first.json()["data"]["submitted_at"]

    listed = kyc_env["client"].get(BASE, headers=kyc_env["headers"]).json()["data"]
    assert listed["total"] == 1
    assert listed["items"][0]["application_id"] == app_id


def test_submit_reports_missing_documents_without_auto_review(kyc_env):
    """验证缺件时提交响应给出明确补件清单，且不进入自动审核（KYC-002，M3 无工作流）。"""
    app_id = _create(kyc_env).json()["data"]["application_id"]
    body = kyc_env["client"].post(
        f"{BASE}/{app_id}/submit", headers=kyc_env["headers"]
    ).json()["data"]
    assert body["document_complete"] is False
    assert "ID_FRONT" in body["missing_documents"]
    assert "ID_BACK" in body["missing_documents"]
    # M3 不启动 LangGraph，SUBMITTED 只是待启动标记，绝不写成 PROCESSING。
    assert body["status"] == "SUBMITTED"


def test_missing_token_returns_401(kyc_env):
    """验证未携带 Token 的申请接口返回 401。"""
    assert kyc_env["client"].get(BASE).status_code == 401
    assert kyc_env["client"].post(BASE, json=_payload()).status_code == 401


def test_unknown_application_returns_404(kyc_env):
    """验证不存在的申请返回 404，而不是空数据成功。"""
    r = kyc_env["client"].get(f"{BASE}/APP-NOT-EXIST", headers=kyc_env["headers"])
    assert r.status_code == 404


def test_all_application_responses_are_unified_four_fields(kyc_env):
    """验证成功与失败响应均为 {code,message,data,request_id} 四字段结构。"""
    created = _create(kyc_env)
    failed = kyc_env["client"].get(f"{BASE}/APP-NOT-EXIST", headers=kyc_env["headers"])
    for r in (created, failed):
        assert set(r.json().keys()) == {"code", "message", "data", "request_id"}
    assert created.json()["code"] == 0
    assert failed.json()["code"] != 0


def test_report_placeholder_is_not_faked_as_success(kyc_env):
    """
    报告接口在「还没有结论」时**不伪造结论**。

    M9 之前这里返回 501；M9 起报告由 MySQL 组装成真实结构，
    但未完成时必须 `phase=IN_PROGRESS` 且 `decision=null`，
    「不伪造成功数据」这条约束的验证方式随之更新（语义不变）。
    """
    app_id = _create(kyc_env).json()["data"]["application_id"]
    r = kyc_env["client"].get(f"{BASE}/{app_id}/report", headers=kyc_env["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 0
    assert body["data"]["phase"] == "IN_PROGRESS"
    assert body["data"]["decision"] is None
    assert body["data"]["account"] is None
