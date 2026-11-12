'''
健康检查的失败测试
测试健康检查接口
验证：python -m pytest backend/tests/test_health.py -q 必须失败。
失败原因只能是「backend.main 不存在 / 没有 app / 没有 /health 路由」，
不得是测试自身语法或断言写错。
看到红之后才允许进入任务 2。
'''
from starlette.testclient import TestClient
from backend.main import app


# client = TestClient(app)
client = TestClient(app)


def test_health_returns_ok():
    '''
    测试健康检查接口是否返回 OK
    assert 断言 如果条件为 False，会抛出 AssertionError 异常
    如果条件为 True，不会抛出异常, 代码继续往下跑
    :return:
    '''
    r = client.get("/health")
    assert r.status_code == 200    # 断言：接口返回码必须等于200（成功）
    body = r.json()
    assert body["code"] == 0    # 断言：返回json里code必须是0
    assert body["data"]["status"] == "ok"     # 断言：status是ok
    assert body["request_id"]     # 断言：request_id不能是空
