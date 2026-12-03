import pytest
import pytest_asyncio
from unittest.mock import patch, MagicMock, AsyncMock

from daemon.api import handlers
from common.models import RuleResource, RuleRequest, EndpointSet

# helper
def create_valid_rule_request_dict():
    """正常なリクエストボディ(辞書)を生成する"""
    return {
        "request_id": "req-20260320-0001",
        "direction": "ingress",
        "action": "allow",
        "time_end": "2026-12-31T23:59:59Z",
        "source": {"ip_cidrs": ["10.0.0.0/8"]},
        "destination": {"ip_cidrs": ["192.168.1.0/24"]},
        "protocol": "tcp",
        "port": 443,
        "target_platform": "cilium",
        "platform_extensions": {}
    }

def create_mock_rule_resource(rule_id: str):
    """モック用の RuleResource を生成する"""
    req = RuleRequest(
        request_id="req-20260320-0001",
        direction="ingress",
        action="allow",
        time_end="2026-12-31T23:59:59Z",
        source=EndpointSet(["10.0.0.0/8"]),
        destination=EndpointSet(["192.168.1.0/24"]),
        protocol="tcp",
        port=443,
        target_platform="cilium",
        platform_extensions={}
    )
    return RuleResource(
        rule_request=req,
        rule_id=rule_id,
        status="ACCEPTED",
        platform_results=[],
        created_at="2026-03-20T10:00:00Z",
        updated_at="2026-03-20T10:00:00Z"
    )

# テスト
@pytest.mark.asyncio
@patch("daemon.api.handlers.job_queue")
async def test_post_rules_success(mock_job_queue):
    """正しいペイロードを受け取り、202 ACCEPTED を返すか"""
    
    expected_rule_id = "rule-7f9202"
    mock_job_queue.put.return_value = expected_rule_id
    
    body = create_valid_rule_request_dict()
    response_data, status_code = await handlers.post_rules(body)
    
    assert status_code == 202
    assert response_data["rule_id"] == expected_rule_id
    assert response_data["request_id"] == body["request_id"]
    assert response_data["status"] == "ACCEPTED"
    assert response_data["target_platform"] == body["target_platform"]
    
    mock_job_queue.put.assert_called_once()

# テスト
@pytest.mark.asyncio
@patch("daemon.api.handlers.rule_store")
async def test_get_rules_success(mock_rule_store):
    """存在する rule_id を指定した場合、200 OK でリソースを返すか"""
    
    test_rule_id = "123e4567-e89b-12d3-a456-426614174000"
    
    mock_resource = create_mock_rule_resource(test_rule_id)
    mock_rule_store.get = AsyncMock(return_value=mock_resource)
    
    response_data, status_code = await handlers.get_rules(test_rule_id)
    
    assert status_code == 200
    assert response_data["rule_id"] == test_rule_id
    assert response_data["status"] == "ACCEPTED"
    mock_rule_store.get.assert_awaited_once_with(test_rule_id)

# 異常系テスト
@pytest.mark.asyncio
async def test_post_rules_validation_error():
    """バリデーションエラー時に 400 Bad Request を返すか"""
    
    body = create_valid_rule_request_dict()
    body["port"] = 999999
    body["direction"] = "invalid_dir"
    
    response_data, status_code = await handlers.post_rules(body)
    
    assert status_code == 400
    assert response_data["code"] == "E1001_INVALID_ARGUMENT"
    assert "port" in response_data["details"]
    assert "direction" in response_data["details"]

# 異常系テスト
@pytest.mark.asyncio
@patch("daemon.api.handlers.rule_store")
async def test_get_rules_not_found(mock_rule_store):
    """存在しない rule_id を指定した場合、404 Not Found を返すか"""
    
    test_rule_id = "99999999-9999-9999-9999-999999999999"
    
    mock_rule_store.get = AsyncMock(return_value=None)
    
    response_data, status_code = await handlers.get_rules(test_rule_id)
    
    assert status_code == 404
    assert response_data["code"] == "E1004_RULE_NOT_FOUND"
    mock_rule_store.get.assert_awaited_once_with(test_rule_id)

# バリデーション
def test_validate_rule_id():
    """_validate_rule_id のテスト"""
    
    assert handlers._validate_rule_id("123e4567-e89b-12d3-a456-426614174000") is None
    
    # 不正なフォーマット
    err = handlers._validate_rule_id("rule-123456")
    assert err is not None
    assert err.code == "E1001_INVALID_ARGUMENT"
    assert "UUID" in err.details["rule_id"]

# バリデーション
def test_validate_rule_request_dict_missing_field():
    """_validate_rule_request_dict のテスト: 必須フィールドの欠落"""
    
    body = create_valid_rule_request_dict()
    del body["action"]
    
    err = handlers._validate_rule_request_dict(body)
    assert err is not None
    assert err.code == "E1002_MISSING_REQUIRED_FIELD"
    assert err.details["field"] == "action"

# バリデーション
def test_validate_rule_request_dict_invalid_cidr():
    """_validate_rule_request_dict のテスト: 不正なIPアドレスフォーマット"""
    
    body = create_valid_rule_request_dict()
    body["source"]["ip_cidrs"] = ["999.999.999.999/32"]
    
    err = handlers._validate_rule_request_dict(body)
    assert err is not None
    assert err.code == "E1001_INVALID_ARGUMENT"
    assert "source.ip_cidrs" in err.details

# バリデーション
def test_validate_rule_request_dict_invalid_time():
    """_validate_rule_request_dict のテスト: 不正な時刻フォーマット"""
    
    body = create_valid_rule_request_dict()
    body["time_end"] = "2026/12/31 23:59:59"  # RFC3339 ではない
    
    err = handlers._validate_rule_request_dict(body)
    assert err is not None
    assert err.code == "E1001_INVALID_ARGUMENT"
    assert "time_end" in err.details

