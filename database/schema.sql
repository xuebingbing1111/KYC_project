-- 教学模拟 KYC 系统：MySQL 8.x 业务库表结构（14 张表，仅 DDL，不含任何业务数据）
-- 由 backend/models 的 SQLAlchemy 元数据自动生成，请勿手工维护。
-- 用法：mysql -u root -p < database/schema.sql
-- 之后运行 `python -m backend.database.seed` 生成虚构演示数据（密码统一 123456）。
--
-- 双存储边界：本文件只描述 MySQL 业务库；LangGraph 的 interrupt / 检查点快照
-- 存放在 SQLite（CHECKPOINT_DB），由程序运行时自动创建，不随仓库分发。

CREATE DATABASE IF NOT EXISTS kyc_project
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE kyc_project;


-- 表：kyc_audit_log
CREATE TABLE kyc_audit_log (
	audit_id VARCHAR(36) NOT NULL, 
	application_id VARCHAR(36), 
	operator_id VARCHAR(36) NOT NULL, 
	action VARCHAR(64) NOT NULL, 
	result VARCHAR(32) NOT NULL, 
	request_id VARCHAR(64), 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (audit_id)
);

-- 表：kyc_review_record
CREATE TABLE kyc_review_record (
	record_id VARCHAR(36) NOT NULL, 
	task_id VARCHAR(36) NOT NULL, 
	application_id VARCHAR(36) NOT NULL, 
	reviewer_id VARCHAR(36) NOT NULL, 
	decision VARCHAR(32) NOT NULL, 
	opinion TEXT, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (record_id)
);

-- 表：kyc_workflow_log
CREATE TABLE kyc_workflow_log (
	event_id VARCHAR(36) NOT NULL, 
	application_id VARCHAR(36) NOT NULL, 
	thread_id VARCHAR(36), 
	node_name VARCHAR(64) NOT NULL, 
	event_type VARCHAR(32) NOT NULL, 
	started_at DATETIME, 
	finished_at DATETIME, 
	duration_ms INTEGER, 
	attempt INTEGER NOT NULL, 
	status VARCHAR(32), 
	reason_code VARCHAR(64), 
	input_summary TEXT, 
	output_summary TEXT, 
	request_id VARCHAR(64), 
	detail_json JSON, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (event_id)
);

-- 表：sys_role
CREATE TABLE sys_role (
	role_id VARCHAR(36) NOT NULL, 
	role_code VARCHAR(32) NOT NULL, 
	role_name VARCHAR(64) NOT NULL, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (role_id), 
	UNIQUE (role_code)
);

-- 表：sys_user
CREATE TABLE sys_user (
	user_id VARCHAR(36) NOT NULL, 
	username VARCHAR(64) NOT NULL, 
	password_hash VARCHAR(255) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (user_id), 
	UNIQUE (username)
);

-- 表：kyc_customer
CREATE TABLE kyc_customer (
	customer_id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	name_encrypted VARCHAR(255), 
	phone_masked VARCHAR(32), 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	updated_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (customer_id), 
	UNIQUE (user_id), 
	FOREIGN KEY(user_id) REFERENCES sys_user (user_id)
);

-- 表：sys_user_role
CREATE TABLE sys_user_role (
	user_role_id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	role_id VARCHAR(36) NOT NULL, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (user_role_id), 
	CONSTRAINT uq_sys_user_role UNIQUE (user_id, role_id), 
	FOREIGN KEY(user_id) REFERENCES sys_user (user_id), 
	FOREIGN KEY(role_id) REFERENCES sys_role (role_id)
);

-- 表：kyc_application
CREATE TABLE kyc_application (
	application_id VARCHAR(36) NOT NULL, 
	customer_id VARCHAR(36) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	account_type VARCHAR(32) NOT NULL, 
	purpose TEXT, 
	applicant_name VARCHAR(255), 
	age INTEGER, 
	occupation VARCHAR(100), 
	phone_masked VARCHAR(32), 
	address TEXT, 
	submitted_at DATETIME, 
	version INTEGER NOT NULL, 
	current_review_stage VARCHAR(32), 
	review_lock_owner VARCHAR(64), 
	review_lock_expires_at DATETIME, 
	final_decision VARCHAR(32), 
	decision_reason VARCHAR(500), 
	account_status VARCHAR(32), 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	updated_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (application_id), 
	FOREIGN KEY(customer_id) REFERENCES kyc_customer (customer_id)
);

-- 表：kyc_account
CREATE TABLE kyc_account (
	account_id VARCHAR(36) NOT NULL, 
	application_id VARCHAR(36) NOT NULL, 
	account_ref_masked VARCHAR(64), 
	status VARCHAR(32) NOT NULL, 
	opened_at DATETIME, 
	failure_reason VARCHAR(255), 
	updated_at DATETIME DEFAULT (now()), 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (account_id), 
	UNIQUE (application_id), 
	FOREIGN KEY(application_id) REFERENCES kyc_application (application_id)
);

-- 表：kyc_document
CREATE TABLE kyc_document (
	document_id VARCHAR(36) NOT NULL, 
	application_id VARCHAR(36) NOT NULL, 
	doc_type VARCHAR(32) NOT NULL, 
	file_name VARCHAR(255) NOT NULL, 
	file_hash VARCHAR(128), 
	file_size INTEGER, 
	storage_key VARCHAR(255) NOT NULL, 
	review_status VARCHAR(32) NOT NULL, 
	uploaded_by VARCHAR(36), 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (document_id), 
	FOREIGN KEY(application_id) REFERENCES kyc_application (application_id)
);

-- 表：kyc_review_task
CREATE TABLE kyc_review_task (
	task_id VARCHAR(36) NOT NULL, 
	application_id VARCHAR(36) NOT NULL, 
	stage VARCHAR(32) NOT NULL, 
	reviewer_role VARCHAR(32) NOT NULL, 
	task_status VARCHAR(32) NOT NULL, 
	interrupt_payload JSON, 
	decision VARCHAR(32), 
	completed_at DATETIME, 
	resume_request_id VARCHAR(64), 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	updated_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (task_id), 
	FOREIGN KEY(application_id) REFERENCES kyc_application (application_id)
);

-- 表：kyc_risk_assessment
CREATE TABLE kyc_risk_assessment (
	assessment_id VARCHAR(36) NOT NULL, 
	application_id VARCHAR(36) NOT NULL, 
	score INTEGER NOT NULL, 
	level VARCHAR(16) NOT NULL, 
	factors_json JSON, 
	rule_version VARCHAR(32) NOT NULL, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (assessment_id), 
	FOREIGN KEY(application_id) REFERENCES kyc_application (application_id)
);

-- 表：kyc_screening
CREATE TABLE kyc_screening (
	screening_id VARCHAR(36) NOT NULL, 
	application_id VARCHAR(36) NOT NULL, 
	candidate_ref VARCHAR(64), 
	match_score FLOAT, 
	review_status VARCHAR(32) NOT NULL, 
	reviewer_id VARCHAR(36), 
	data_version VARCHAR(32), 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (screening_id), 
	FOREIGN KEY(application_id) REFERENCES kyc_application (application_id)
);

-- 表：kyc_verification
CREATE TABLE kyc_verification (
	verification_id VARCHAR(36) NOT NULL, 
	application_id VARCHAR(36) NOT NULL, 
	check_type VARCHAR(32) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	provider VARCHAR(64), 
	evidence_json JSON, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (verification_id), 
	FOREIGN KEY(application_id) REFERENCES kyc_application (application_id)
);
