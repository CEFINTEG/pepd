import pytest
import asyncio
from unittest.mock import MagicMock, AsyncMock, call

from common.models import RuleRequest, RuleResource, EndpointSet
from common.exceptions import PepdError
from daemon.dispatcher import Dispatcher


# helper
def create_dummy_rule_resource(rule_id="rule-dispatch-001") -> RuleResource:
    """テスト用のダミー RuleResource を生成する"""
    req = RuleRequest(
        request_id=f"req-{rule_id}",
        direction="ingress",
        action="allow",
        time_end="2026-12-31T23:59:59Z",
        source=EndpointSet(["10.0.0.0/8"]),
        destination=EndpointSet(["192.168.0.0/16"]),
        protocol="tcp",
        port=80,
        target_platform="cilium",
        platform_extensions={}
    )
    return RuleResource(
        rule_request=req,
        rule_id=rule_id,
        status="ACCEPTED",
        platform_results=[],
        created_at="2026-08-20T12:00:00Z",
        updated_at="2026-08-20T12:00:00Z"
    )


# fixture
@pytest.fixture
def mock_job_queue():
    """JobQueue の非同期モック"""
    return AsyncMock()

@pytest.fixture
def mock_rule_store():
    """RuleStore の非同期モック"""
    return AsyncMock()

@pytest.fixture
def mock_controller():
    """Controller の非同期モック"""
    return AsyncMock()

@pytest.fixture
def dispatcher(mock_job_queue, mock_rule_store, mock_controller):
    """テスト対象の Dispatcher インスタンス"""
    return Dispatcher(mock_job_queue, mock_rule_store, mock_controller)


# テスト
@pytest.mark.asyncio
async def test_dispatch_create_job(dispatcher, mock_job_queue, mock_rule_store, mock_controller):
    """
    CREATE ジョブ取得時、
    store.insert() -> controller.create() の順で呼ばれるか
    """
    dummy_resource = create_dummy_rule_resource()
    
    mock_job_queue.get.side_effect = [
        (dummy_resource, "CREATE"),
        asyncio.CancelledError()
    ]
    
    await dispatcher.start()
    
    mock_rule_store.insert.assert_called_once_with(dummy_resource)
    mock_controller.create.assert_called_once_with(dummy_resource)
    mock_controller.delete.assert_not_called()

# テスト
@pytest.mark.asyncio
async def test_dispatch_delete_job(dispatcher, mock_job_queue, mock_rule_store, mock_controller):
    """
    DELETE / EXPIRE ジョブ取得時、
    store.insert() は呼ばれず、controller.delete() に job_type が正しく渡されるか
    """
    dummy_resource = create_dummy_rule_resource()
    
    mock_job_queue.get.side_effect = [
        (dummy_resource, "DELETE"),
        (dummy_resource, "EXPIRE"),
        asyncio.CancelledError()
    ]
    
    await dispatcher.start()
    
    mock_rule_store.insert.assert_not_called()
    
    expected_calls = [
        call(dummy_resource, job_type="DELETE"),
        call(dummy_resource, job_type="EXPIRE")
    ]
    mock_controller.delete.assert_has_calls(expected_calls, any_order=False)

# 異常系テスト
@pytest.mark.asyncio
async def test_dispatch_unknown_job_type(dispatcher, mock_job_queue, mock_controller, mock_rule_store):
    """
    未知の job_type が渡された場合、スキップして処理が続行されるか
    """
    dummy_resource = create_dummy_rule_resource()
    
    mock_job_queue.get.side_effect = [
        (dummy_resource, "UNKNOWN_TYPE"),
        asyncio.CancelledError()
    ]
    
    await dispatcher.start()
    
    mock_rule_store.insert.assert_not_called()
    mock_controller.create.assert_not_called()
    mock_controller.delete.assert_not_called()


# 異常系テスト
@pytest.mark.asyncio
async def test_dispatch_handles_pepd_error(dispatcher, mock_job_queue, mock_controller, mock_rule_store):
    """
    コントローラー側で PepdError が発生しても、
    ループが破綻せずに次の処理を続行できるか
    """
    dummy_resource_1 = create_dummy_rule_resource("rule-001")
    dummy_resource_2 = create_dummy_rule_resource("rule-002")
    
    mock_controller.create.side_effect = [
        PepdError("Database error", "E9003"),
        None
    ]
    
    mock_job_queue.get.side_effect = [
        (dummy_resource_1, "CREATE"),
        (dummy_resource_2, "CREATE"),
        asyncio.CancelledError()
    ]
    
    await dispatcher.start()
    
    assert mock_controller.create.call_count == 2

