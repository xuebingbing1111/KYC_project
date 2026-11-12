'''
测试模型  写模型结构测试
'''
from sqlalchemy import create_engine, inspect
import backend.models  # noqa: F401  触发全部模型注册
from backend.database.connection import Base



EXPECTED_TABLES = {
    "sys_user", "sys_role", "sys_user_role",
    "kyc_customer", "kyc_application", "kyc_document",
    "kyc_verification", "kyc_screening", "kyc_risk_assessment",
    "kyc_review_task", "kyc_review_record", "kyc_account",
    "kyc_workflow_log", "kyc_audit_log",
}


def test_all_14_tables_registered():
    '''
    测试所有数据库表是否已注册
    :return:
    '''
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES


def test_tables_created_in_sqlite():
    '''
    测试所有数据库表是否已在 SQLite 数据库中创建
    :return:
    '''
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    assert EXPECTED_TABLES.issubset(set(inspect(engine).get_table_names()))


import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
import backend.models as m


def _mem_session():
    """每个约束测试用独立的 SQLite 内存库，互不污染。"""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def _add_application(s, app_id):
    """向测试会话插入一条申请记录，供唯一约束测试复用。"""
    s.add(m.KycApplication(
        application_id=app_id, customer_id="C-CONSTRAINT", status="DRAFT",
        account_type="Ⅰ类账户", purpose="教学模拟",
    ))


def test_application_id_is_unique():
    """验证重复 application_id 触发 IntegrityError。"""
    with _mem_session() as s:
        _add_application(s, "APP-CONSTRAINT-1")
        s.commit()
        _add_application(s, "APP-CONSTRAINT-1")
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


def test_one_application_has_at_most_one_account():
    """验证同一申请不能创建两个账户。"""
    with _mem_session() as s:
        _add_application(s, "APP-CONSTRAINT-2")
        s.commit()
        s.add(m.KycAccount(account_id="ACC-1", application_id="APP-CONSTRAINT-2", status="OPENED"))
        s.add(m.KycAccount(account_id="ACC-2", application_id="APP-CONSTRAINT-2", status="OPENED"))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


def test_user_role_binding_is_unique():
    """验证同一用户与角色的绑定不可重复。"""
    with _mem_session() as s:
        s.add(m.SysUserRole(user_role_id="UR-1", user_id="U-1", role_id="R-1"))
        s.commit()
        s.add(m.SysUserRole(user_role_id="UR-2", user_id="U-1", role_id="R-1"))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


def test_review_records_are_append_only():
    """验证审核记录为追加式，两条历史决定均被完整保留。"""
    with _mem_session() as s:
        s.add(m.KycReviewRecord(
            record_id="RR-1", task_id="TASK-1", application_id="APP-1",
            reviewer_id="reviewer_demo", decision="ESCALATE", opinion="需合规复核",
        ))
        s.add(m.KycReviewRecord(
            record_id="RR-2", task_id="TASK-1", application_id="APP-1",
            reviewer_id="officer_demo", decision="APPROVE", opinion="候选可排除",
        ))
        s.commit()
        rows = s.query(m.KycReviewRecord).filter_by(task_id="TASK-1").order_by(m.KycReviewRecord.record_id).all()
        assert len(rows) == 2
        assert [r.decision for r in rows] == ["ESCALATE", "APPROVE"]
        assert rows[0].opinion == "需合规复核"