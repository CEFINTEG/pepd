import pytest
import logging
import os
from common.models import NormalLogEvent, AuditLogEvent
from common.logging import CEFFormatter, setup_async_logging, get_async_logger
import common.logging as logging_module

# CEFFormatter 単体テスト
# テスト
def test_cef_formatter_normal_event():
    """NormalLogEvent が正しい CEF 形式の文字列に変換される"""
    formatter = CEFFormatter(vendor="TestVendor", product="TestProd", version="1.1")
    
    event = NormalLogEvent(
        signature_id="PEPD-1001",
        name="RuleApplyCompleted",
        request_id="req-123",
        message="apply completed",
        action="Create",
        component="queue.worker"
    )
    
    # ログレベル INFO=20
    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname="", lineno=0,
        msg=event, args=(), exc_info=None
    )
    
    result = formatter.format(record)
    
    # CEFヘッダ
    assert result.startswith("CEF:0|TestVendor|TestProd|1.1|PEPD-1001|RuleApplyCompleted|5|")
    # Extension
    assert "timestamp=" in result
    assert "request_id=req-123" in result
    assert "message=apply completed" in result
    assert "action=Create" in result
    assert "component=queue.worker" in result
    # None の確認
    assert "error_code=" not in result

# AsyncPoolLogger の結合テスト

# テストケース
@pytest.fixture
def reset_logger():
    """テストごとにグローバルな非同期ロガーをリセットする"""
    yield
    logging_module._async_logger = None

# テスト
def test_async_pool_logger(tmp_path, reset_logger):
    """非同期ロガーが正しくファイルに書き込み、shutdown で待機するか"""
    normal_log_file = tmp_path / "pepd.log"
    audit_log_file = tmp_path / "pepd-audit.log"
    
    # 初期化
    setup_async_logging(
        normal_log_path=str(normal_log_file),
        audit_log_path=str(audit_log_file),
        log_level=logging.INFO
    )
    
    logger = get_async_logger()
    
    # メインスレッドはブロックされないこと
    normal_event = NormalLogEvent(
        signature_id="PEPD-1001",
        name="TestNormal",
        request_id="req-1",
        message="normal log message"
    )
    logger.emit_normal(logging.INFO, normal_event)
    
    audit_event = AuditLogEvent(
        signature_id="PEPD-2001",
        name="TestAudit",
        request_id="req-2",
        actor="admin",
        rule_id="rule-1",
        result="success",
        message="audit log message"
    )
    logger.emit_audit(logging.INFO, audit_event)
    
    logger.shutdown()
    
    # ファイル検証
    assert normal_log_file.exists()
    assert audit_log_file.exists()
    
    # 通常ログの内容確認
    normal_content = normal_log_file.read_text(encoding='utf-8')
    assert "PEPD-1001" in normal_content
    assert "TestNormal" in normal_content
    assert "req-1" in normal_content
    assert "normal log message" in normal_content
    
    # 監査ログの内容確認
    audit_content = audit_log_file.read_text(encoding='utf-8')
    assert "PEPD-2001" in audit_content
    assert "TestAudit" in audit_content
    assert "req-2" in audit_content
    assert "actor=admin" in audit_content
    assert "rule_id=rule-1" in audit_content
    assert "result=success" in audit_content

