'''
M0 收尾的失败测试：验证工程底座的三个硬约束。

按 TDD：先看到这三条红，再分别修复
config.py（明文口令） / connection.py（settings 未定义、导入即连库） /
model_client.py（导入时缺 Key 即抛异常）。
'''
import importlib


def test_config_source_has_no_plaintext_password():
    """代码里不许写明文口令；真实口令只能来自 backend/.env。"""
    from pathlib import Path
    cfg = importlib.import_module("backend.config")
    src = Path(cfg.__file__).read_text(encoding="utf-8")
    assert "123456" not in src
    assert "load_dotenv" in src  # 必须加载 .env，否则配置不生效


def test_connection_module_import_is_lazy_and_safe():
    """验证 database.connection 可安全导入且惰性创建 engine，不触发连库。"""
    conn = importlib.import_module("backend.database.connection")
    assert conn.Base is not None
    assert callable(conn.get_db)


def test_model_client_import_does_not_require_api_key(monkeypatch):
    """验证未配置 DEEPSEEK_API_KEY 时模型客户端仍可导入，且提供 get_llm 惰性入口。"""
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    mc = importlib.reload(importlib.import_module("backend.ai.model_client"))
    assert callable(mc.get_llm)
