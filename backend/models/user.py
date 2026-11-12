'''
用户模型  用户与角色三张表
'''
from datetime import datetime
from sqlalchemy import String, DateTime, func, UniqueConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.connection import Base




class SysUser(Base):
    '''
    用户模型
    作用：定义用户表的字段与关系
    字段：
    user_id: 用户ID（主键）
    username: 用户名（唯一）
    password_hash: 密码哈希值
    status: 状态（默认ACTIVE）
    created_at: 创建时间（默认当前时间）
    '''
    __tablename__ = 'sys_user'
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SysRole(Base):
    '''
    角色模型
    作用：定义系统角色（CUSTOMER / KYC_REVIEWER / COMPLIANCE_OFFICER / ADMIN）
    role_code 唯一，权限判定只认后端 Token 解析出的角色编码。
    '''
    __tablename__ = 'sys_role'
    role_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    role_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    role_name: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SysUserRole(Base):
    '''
    用户角色关联模型
    作用：一个用户可以拥有多个角色；同一用户与角色的绑定不允许重复。
    '''
    __tablename__ = 'sys_user_role'
    user_role_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey('sys_user.user_id'), nullable=False)
    role_id: Mapped[str] = mapped_column(String(36), ForeignKey('sys_role.role_id'), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    __table_args__ = (
        UniqueConstraint('user_id', 'role_id', name='uq_sys_user_role'),
    )

