import pytest
import asyncio
import pytest_asyncio
import time
from datetime import datetime, timezone, timedelta

from common.models import RuleRequest, EndpointSet
from daemon.impl.job_queue_impl import AsyncDelayQueueWithKey
from common.exceptions import PepdError, PepdFatalError, PepdTemporaryError

# テスト用関数
def create_dummy_request(request_id="req-123") -> RuleRequest:
    """テスト用の RuleRequest を生成する"""
    return RuleRequest(
        request_id=request_id,
        direction="ingress",
        action="allow",
        time_end="2024-12-31T23:59:59Z",
        source=EndpointSet(["192.168.1.0/24"]),
        destination=EndpointSet(["10.0.0.0/8"]),
        protocol="tcp",
        port=80,
        target_platform="cilium",
        platform_extensions=None
    )

def get_future_rfc3339(seconds: int) -> str:
    """現在時刻から指定秒数後の時刻を RFC3339 形式で返す"""
    dt = datetime.now(timezone.utc) + timedelta(seconds=seconds)
    return dt.isoformat(timespec='microseconds').replace("+00:00", "Z")

# テストケース
@pytest_asyncio.fixture
async def queue():
    """テストごとに新しいキューのインスタンスを生成する"""
    return AsyncDelayQueueWithKey()

# テスト
@pytest.mark.asyncio
async def test_put_and_get_by_key_same_loop(queue):
    """キューに登録し、同じループ内から get_by_key で取得"""
    dummy_req = create_dummy_request()
    execute_at = get_future_rfc3339(10)
    
    rule_id = queue.put(dummy_req, execute_at)
    await asyncio.sleep(0.01)
    result_res = await queue.get_by_key(rule_id)
    
    assert result_res is not None
    assert result_res.rule_request.request_id == dummy_req.request_id

# テスト
@pytest.mark.asyncio
async def test_delay_get(queue):
    """指定した時間が経過するまで get() はブロック、指定時間経過後に取得"""
    dummy_req = create_dummy_request()
    delay_seconds = 1
    execute_at = get_future_rfc3339(delay_seconds)
    
    queue.put(dummy_req, execute_at)
    
    start_time = time.time()
    
    result_res, job_type = await queue.get()
    
    elapsed_time = time.time() - start_time
    
    assert result_res is not None
    assert result_res.rule_request.request_id == dummy_req.request_id
    assert elapsed_time >= 0.9

# テスト
@pytest.mark.asyncio
async def test_delete_by_key(queue):
    """キューに登録後、delete_by_key で削除"""
    dummy_req = create_dummy_request()
    execute_at = get_future_rfc3339(10)
    rule_id = queue.put(dummy_req, execute_at)
    
    queue.delete_by_key(rule_id)
    
    await asyncio.sleep(0.01)
    
    result = await queue.get_by_key(rule_id)
    assert result is None

# テスト
@pytest.mark.asyncio
async def test_put_with_explicit_rule_id(queue):
    """明示的に rule_id を指定して put した場合、その ID が使われるか"""
    dummy_req = create_dummy_request()
    execute_at = get_future_rfc3339(10)
    custom_id = "custom-rule-id-999"
    
    rule_id = queue.put(dummy_req, execute_at, rule_id=custom_id)
    assert rule_id == custom_id
    
    await asyncio.sleep(0.01)
    result_res = await queue.get_by_key(custom_id)
    assert result_res is not None
    assert result_res.rule_id == custom_id

# 異常系テスト
def test_init_outside_event_loop():
    """
    非同期イベントループ外でキューを初期化した場合、
    PepdFatalError (復旧不可能エラー) が発生するか
    """
    with pytest.raises(PepdFatalError) as exc_info:
        AsyncDelayQueueWithKey()
    
    assert "Event loop is not running" in str(exc_info.value)

# 異常系テスト
@pytest.mark.asyncio
async def test_put_invalid_datetime_format(queue):
    """
    不正な日時文字列を put() に渡した場合、
    PepdError (E1001_INVALID_ARGUMENT) が発生するか
    """
    dummy_req = create_dummy_request()
    
    with pytest.raises(PepdError) as exc_info:
        queue.put(dummy_req, "2026-13-99T99:99:99Z")
    
    assert exc_info.value.error_code == "E1001_INVALID_ARGUMENT"
    assert "Invalid execute_at format" in exc_info.value.message

# 異常系テスト
@pytest.mark.asyncio
async def test_put_queue_full():
    """
    キューが max_size に達している状態で put() した場合、
    PepdTemporaryError (E9002_QUEUE_FULL) が発生するか
    """
    small_queue = AsyncDelayQueueWithKey(max_size=1)
    
    dummy_req_1 = create_dummy_request("req-1")
    dummy_req_2 = create_dummy_request("req-2")
    execute_at = get_future_rfc3339(10)
    
    rule_id_1 = small_queue.put(dummy_req_1, execute_at)
    assert rule_id_1 is not None
   
    await asyncio.sleep(0.01)

    with pytest.raises(PepdTemporaryError) as exc_info:
        small_queue.put(dummy_req_2, execute_at)
        
    assert exc_info.value.error_code == "E9002_QUEUE_FULL"
    assert "queue is currently full" in exc_info.value.message

