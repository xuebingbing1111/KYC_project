'''
数据库连接与会话管理模块 connection.py

engine 采用惰性创建：导入本模块不会连接数据库，
只有真正需要会话或建表时才调用 get_engine()。
'''

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from backend import config

_engine = None


def get_engine():
    '''惰性创建并返回全局 engine，连接串来自 config.DATABASE_URL'''
    global _engine
    if _engine is None:
        _engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, echo=False)
    return _engine


SessionLocal = sessionmaker(autocommit=False, autoflush=False)


class Base(DeclarativeBase):
    '''ORM 基类'''
    pass


def get_db():
    '''获取数据库会话（供 FastAPI 依赖注入使用）'''
    db = SessionLocal(bind=get_engine())
    try:
        yield db
    finally:
        db.close()
