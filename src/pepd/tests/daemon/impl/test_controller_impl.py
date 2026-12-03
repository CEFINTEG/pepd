import pytest
import pytest_asyncio
from unittest.mock import MagicMock, AsyncMock, call

from common.models import RuleRequest, RuleResource, EndpointSet, ValidationFormat
from common.exceptions import DeviceConfigurationError

from daemon.impl.controller_impl import ControllerImpl

# helper
def create_dummy_rule_resource(rule_id="rule-test-001", status="ACCEPTED") -> RuleResource:
    """テスト用のダミー RuleResource を生成する"""
    req = RuleRequest(
        request_id=f"req-{rule_id}",
        direction="ingress",
        action="allow",
        time_end="2026-12-31T23:59:59Z",
        source=EndpointSet(["192.168.1.0/24"]),
        destination=EndpointSet(["0.0.0.0/0"]),
        protocol="tcp",
        port=443,
        target_platform="cilium",
        platform_extensions={}
    )
    return RuleResource(
        rule_request=req,
        rule_id=rule_id,
        status=status,
        platform_results=[],
        created_at="2026-08-20T12:00:00Z",
        updated_at="2026-08-20T12:00:00Z"
    )


# fixture
@pytest_asyncio.fixture
def mock_rule_store():
    """RuleStore の非同期モック"""
    store = AsyncMock()
    store.get.return_value = create_dummy_rule_resource(status="APPLIED")
    return store

@pytest_asyncio.fixture
def mock_job_queue():
    """JobQueue の同期モック (put は同期メソッドのため MagicMock)"""
    return MagicMock()

@pytest_asyncio.fixture
def mock_adapter():
    """DeviceAdapter の非同期モック"""
    adapter = AsyncMock()
    adapter.validate.return_value = ValidationFormat(valid=True, errors=[])
    return adapter

@pytest_asyncio.fixture
def mock_adapter_factory(mock_adapter):
    """DeviceAdapterFactory のモック(create_adapterでモックAdapterを返す)"""
    factory = MagicMock()
    factory.create_adapter = AsyncMock(return_value=mock_adapter)
    return factory

@pytest_asyncio.fixture
def controller(mock_rule_store, mock_job_queue, mock_adapter_factory):
    """テスト対象の ControllerImpl インスタンス"""
    return ControllerImpl(mock_rule_store, mock_job_queue, mock_adapter_factory)


# テスト
@pytest.mark.asyncio
async def test_create_success(controller, mock_rule_store, mock_job_queue, mock_adapter):
    """
    create() が呼び出された時、
    APPLYING更新 -> アダプタ操作 -> キュー登録 -> APPLIED更新 の順で実行されるか
    """
    dummy_resource = create_dummy_rule_resource()

    await controller.create(dummy_resource)

    expected_calls = [
        call(dummy_resource.rule_id, "APPLYING"),
        call(dummy_resource.rule_id, "APPLIED")
    ]
    mock_rule_store.update_status.assert_has_calls(expected_calls, any_order=False)

    mock_adapter.connect.assert_called_once()
    mock_adapter.set_config.assert_called_once_with(dummy_resource, operation="CREATE")
    mock_adapter.disconnect.assert_called_once()

    mock_job_queue.put.assert_called_once()
    args, kwargs = mock_job_queue.put.call_args
    job_type = kwargs.get("job_type") if "job_type" in kwargs else (args[2] if len(args) > 2 else None)
    assert job_type == "EXPIRE"
    assert kwargs.get("rule_id") == dummy_resource.rule_id

# テスト
@pytest.mark.asyncio
async def test_create_failure(controller, mock_rule_store, mock_adapter):
    """
    create() 内でアダプターがエラーを投げた場合、
    FAILEDステータスになり、disconnectが確実に呼ばれるか
    """
    dummy_resource = create_dummy_rule_resource()
    mock_adapter.set_config.side_effect = DeviceConfigurationError("Adapter Failed")

    await controller.create(dummy_resource)

    expected_calls = [
        call(dummy_resource.rule_id, "APPLYING"),
        call(dummy_resource.rule_id, "FAILED")
    ]
    mock_rule_store.update_status.assert_has_calls(expected_calls, any_order=False)
    mock_adapter.disconnect.assert_called_once()

# テスト
@pytest.mark.asyncio
async def test_delete_success_expire(controller, mock_rule_store, mock_adapter):
    """
    delete() が job_type="EXPIRE" で呼ばれた時、最終ステータスが EXPIRED になるか
    """
    dummy_resource = create_dummy_rule_resource()
    mock_rule_store.get.return_value = create_dummy_rule_resource(status="APPLIED")

    await controller.delete(dummy_resource, job_type="EXPIRE")

    expected_calls = [
        call(dummy_resource.rule_id, "APPLYING"),
        call(dummy_resource.rule_id, "EXPIRED")
    ]
    mock_rule_store.update_status.assert_has_calls(expected_calls, any_order=False)
    mock_adapter.set_config.assert_called_once_with(dummy_resource, operation="DELETE")

# テスト
@pytest.mark.asyncio
async def test_delete_success_revoke(controller, mock_rule_store, mock_adapter):
    """
    delete() が job_type="DELETE"で呼ばれた時、
    最終ステータスが REVOKED になるか
    """
    dummy_resource = create_dummy_rule_resource()
    mock_rule_store.get.return_value = create_dummy_rule_resource(status="APPLIED")

    await controller.delete(dummy_resource, job_type="DELETE")

    expected_calls = [
        call(dummy_resource.rule_id, "APPLYING"),
        call(dummy_resource.rule_id, "REVOKED")
    ]
    mock_rule_store.update_status.assert_has_calls(expected_calls, any_order=False)
    mock_adapter.set_config.assert_called_once_with(dummy_resource, operation="DELETE")

# テスト
@pytest.mark.asyncio
async def test_delete_skip_already_expired(controller, mock_rule_store, mock_adapter):
    """
    すでに EXPIRED/REVOKED の場合は、何もせずスキップされるか
    """
    dummy_resource = create_dummy_rule_resource()
    mock_rule_store.get.return_value = create_dummy_rule_resource(status="EXPIRED")

    await controller.delete(dummy_resource, job_type="EXPIRE")

    mock_rule_store.update_status.assert_not_called()
    mock_adapter.connect.assert_not_called()

# テスト
@pytest.mark.asyncio
async def test_delete_requeue_applying(controller, mock_rule_store, mock_job_queue, mock_adapter):
    """
    まだ APPLYING(適用中) などのステータスの場合、
    数秒後のキューにジョブが再登録(リトライ)されるか
    """
    dummy_resource = create_dummy_rule_resource()
    mock_rule_store.get.return_value = create_dummy_rule_resource(status="APPLYING")

    await controller.delete(dummy_resource, job_type="DELETE")

    mock_adapter.connect.assert_not_called()
    mock_job_queue.put.assert_called_once()
    args, kwargs = mock_job_queue.put.call_args
    job_type = kwargs.get("job_type") if "job_type" in kwargs else (args[2] if len(args) > 2 else None)
    assert job_type == "DELETE"


@pytest.mark.asyncio
async def test_validate_connects_and_disconnects_adapter(controller, mock_adapter):
    """
    connect/disconnect が正しく await されているか
    """
    rule_request = create_dummy_rule_resource().rule_request

    result = await controller.validate(rule_request)

    assert result.valid is True
    mock_adapter.connect.assert_awaited_once()
    mock_adapter.validate.assert_awaited_once_with(rule_request)
    mock_adapter.disconnect.assert_awaited_once()
