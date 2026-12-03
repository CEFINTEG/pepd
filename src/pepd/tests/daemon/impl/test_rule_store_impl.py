import pytest
import pytest_asyncio
import sqlite3
import aiosqlite
import json
from datetime import datetime, timezone, timedelta

from unittest.mock import patch

from common.models import RuleRequest, RuleResource, EndpointSet
from daemon.impl.rule_store_impl import RuleStoreImpl
from common.exceptions import PepdError, PepdTemporaryError

# ヘルパー関数
def create_dummy_rule_resource(rule_id="rule-test-001") -> RuleResource:
    """テスト用のダミー RuleResource を生成する"""
    req = RuleRequest(
        request_id=f"req-{rule_id}",
        direction="ingress",
        action="allow",
        time_end="2026-12-31T23:59:59Z",
        source=EndpointSet(["192.168.1.0/24", "10.0.0.1/32"]),
        destination=EndpointSet(["0.0.0.0/0"]),
        protocol="tcp",
        port=443,
        target_platform="cilium",
        platform_extensions={"k8s_namespace": "default"}
    )
    
    return RuleResource(
        rule_request=req,
        rule_id=rule_id,
        status="ACCEPTED",
        platform_results=["cilium: pending"],
        created_at="2026-08-20T12:00:00Z",
        updated_at="2026-08-20T12:00:00Z"
    )

def create_dummy_resource(rule_id: str, status: str, target_platform: str, minutes_offset: int) -> RuleResource:
    """テスト用のダミーリソースを生成する（作成時間を少しずつずらす）"""
    dt = datetime.now(timezone.utc) + timedelta(minutes=minutes_offset)
    time_str = dt.isoformat(timespec='seconds').replace("+00:00", "Z")

    req = RuleRequest(
        request_id=f"req-{rule_id}",
        direction="ingress",
        action="allow",
        time_end="2026-12-31T23:59:59Z",
        source=EndpointSet(["10.0.0.0/8"]),
        destination=EndpointSet(["192.168.0.0/16"]),
        protocol="tcp",
        port=80,
        target_platform=target_platform,
        platform_extensions={}
    )
    return RuleResource(
        rule_request=req,
        rule_id=rule_id,
        status=status,
        platform_results=[],
        created_at=time_str,
        updated_at=time_str
    )

def get_future_rfc3339(days: int) -> str:
    """現在時刻から指定日数後の時刻を RFC3339 形式で返す"""
    dt = datetime.now(timezone.utc) + timedelta(days=days)
    return dt.isoformat(timespec='microseconds').replace("+00:00", "Z")


# fixture
@pytest_asyncio.fixture
async def rule_store(tmp_path):
    """
    テストごとに新しい SQLite DB ファイルを tmp_path に作成しする
    テーブルを初期化した RuleStoreImpl インスタンスを提供する
    """
    db_path = str(tmp_path / "test_pepd.db")
    store = RuleStoreImpl(db_path)
    await store.init_db()
    
    return store

@pytest_asyncio.fixture
async def populated_store(tmp_path):
    """5件のテストデータが登録された RuleStoreImpl を提供するフィクスチャ"""
    db_path = str(tmp_path / "test_list_rules.db")

    store = RuleStoreImpl(db_path)
    await store.init_db()

    resources = [
        create_dummy_resource("rule-1", "ACCEPTED", "cilium", minutes_offset=5),
        create_dummy_resource("rule-2", "ACCEPTED", "nsx", minutes_offset=4),
        create_dummy_resource("rule-3", "PARTIAL", "cilium", minutes_offset=3),
        create_dummy_resource("rule-4", "ERROR", "nsx", minutes_offset=2),
        create_dummy_resource("rule-5", "ACCEPTED", "cilium", minutes_offset=1),
    ]

    for r in resources:
        await store.insert(r)

    return store


# テストケース
@pytest.mark.asyncio
async def test_init_db(rule_store):
    """【テスト】データベースの初期化が行われ、テーブルが存在するか"""
    async with aiosqlite.connect(rule_store.db_path) as db:
        # sqlite_master からテーブル情報取得
        async with db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='rule_resources'") as cursor:
            row = await cursor.fetchone()
            assert row is not None
            assert row[0] == "rule_resources"
            
        # WALモード確認
        async with db.execute("PRAGMA journal_mode;") as cursor:
            row = await cursor.fetchone()
            assert row[0].lower() == "wal"

# テスト
@pytest.mark.asyncio
async def test_insert_and_get(rule_store):
    """ルールの登録(insert)と、ID指定での取得(get)が正しく行えるか"""
    dummy_resource = create_dummy_rule_resource("rule-123")
    
    # 登録
    await rule_store.insert(dummy_resource)
    # 取得
    fetched_resource = await rule_store.get("rule-123")
    # 取得確認
    assert fetched_resource is not None
    assert fetched_resource.rule_id == "rule-123"
    assert fetched_resource.status == "ACCEPTED"
    assert fetched_resource.platform_results == ["cilium: pending"]
    
    # RuleRequest 内部確認
    req = fetched_resource.rule_request
    assert req.request_id == "req-rule-123"
    assert req.direction == "ingress"
    assert req.source.ip_cidrs == ["192.168.1.0/24", "10.0.0.1/32"]
    assert req.destination.ip_cidrs == ["0.0.0.0/0"]
    assert req.platform_extensions == {"k8s_namespace": "default"}

# テスト
@pytest.mark.asyncio
async def test_get_not_found(rule_store):
    """存在しないルールIDを指定した場合、Noneが返却されるか"""
    fetched_resource = await rule_store.get("non-existent-rule")
    assert fetched_resource is None

# テスト
@pytest.mark.asyncio
async def test_update_time_end(rule_store):
    """指定したルールIDの有効期限(time_end)を正しく更新できるか"""
    dummy_resource = create_dummy_rule_resource("rule-456")
    await rule_store.insert(dummy_resource)
    
    # 更新前の updated_at
    original_updated_at = dummy_resource.updated_at
    
    # 新しい期限を設定(30日後)
    new_time_end = get_future_rfc3339(30)
    
    # 有効期限更新
    await rule_store.update_time_end("rule-456", new_time_end)
    
    # 更新結果取得
    fetched_resource = await rule_store.get("rule-456")
    
    assert fetched_resource is not None
    # time_end
    assert fetched_resource.rule_request.time_end == new_time_end
    # updated_at
    assert fetched_resource.updated_at != original_updated_at

# テスト
@pytest.mark.asyncio
async def test_update_status(rule_store):
    """
    指定したルールIDのステータス(status)を正しく更新できるか
    """
    dummy_resource = create_dummy_rule_resource("rule-status-update")
    await rule_store.insert(dummy_resource)

    # 更新前の情報記録
    original_updated_at = dummy_resource.updated_at
    original_status = dummy_resource.status  # "ACCEPTED" のはず

    # ステータスの更新(APPLYING)
    await rule_store.update_status("rule-status-update", "APPLYING")

    # 更新結果取得
    fetched_resource = await rule_store.get("rule-status-update")

    assert fetched_resource is not None
    assert fetched_resource.status == "APPLYING"
    assert fetched_resource.status != original_status
    assert fetched_resource.updated_at != original_updated_at

# テスト
@pytest.mark.asyncio
async def test_list_rules_no_filters(populated_store):
    """
    フィルタなしで全件取得し、降順にソートされているか
    """
    results = await populated_store.list_rules(page=1, page_size=10)
    
    assert len(results) == 5
    assert results[0].rule_id == "rule-1"
    assert results[-1].rule_id == "rule-5"

# テスト
@pytest.mark.asyncio
async def test_list_rules_filter_by_status(populated_store):
    """
    status で正しくフィルタリングできるか
    """
    results = await populated_store.list_rules(status="ACCEPTED", page=1, page_size=10)
    
    assert len(results) == 3
    assert all(r.status == "ACCEPTED" for r in results)
    assert results[0].rule_id == "rule-1"

# テスト
@pytest.mark.asyncio
async def test_list_rules_filter_by_target_platform(populated_store):
    """
    target_platform で正しくフィルタリングできるか
    """
    results = await populated_store.list_rules(target_platform="nsx", page=1, page_size=10)
    
    assert len(results) == 2
    assert all(r.rule_request.target_platform == "nsx" for r in results)

# テスト
@pytest.mark.asyncio
async def test_list_rules_pagination(populated_store):
    """
    ページネーション (page, page_size) が正しく機能するか
    """
    # 1ページ目
    page1 = await populated_store.list_rules(page=1, page_size=2)
    assert len(page1) == 2
    assert page1[0].rule_id == "rule-1"
    assert page1[1].rule_id == "rule-2"
    
    # 2ページ目
    page2 = await populated_store.list_rules(page=2, page_size=2)
    assert len(page2) == 2
    assert page2[0].rule_id == "rule-3"
    assert page2[1].rule_id == "rule-4"
    
    # 3ページ目
    page3 = await populated_store.list_rules(page=3, page_size=2)
    assert len(page3) == 1
    assert page3[0].rule_id == "rule-5"

# テスト
@pytest.mark.asyncio
async def test_list_rules_empty_result(populated_store):
    """
    条件に合致しない場合、空のリストが返るか
    """
    results = await populated_store.list_rules(status="UNKNOWN_STATUS")
    assert results == []
    assert isinstance(results, list)

# 異常系テスト
@pytest.mark.asyncio
async def test_insert_integrity_error(rule_store):
    """
    同じ rule_id を二重に登録した場合(UNIQUE制約違反)、
    sqlite3.IntegrityError が PepdError に変換されるか
    """
    dummy_resource = create_dummy_rule_resource("rule-duplicate")

    await rule_store.insert(dummy_resource)

    with pytest.raises(PepdError) as exc_info:
        await rule_store.insert(dummy_resource)

    assert exc_info.value.error_code == "E9003_DATASTORE_ERROR"
    assert "Database integrity error" in exc_info.value.message

# 異常系テスト
@pytest.mark.asyncio
async def test_get_data_corruption(rule_store):
    """
    DB内のJSONデータが破損している場合、
    JSONDecodeError が PepdError に変換されるか
    """
    dummy_resource = create_dummy_rule_resource("rule-corrupt")
    await rule_store.insert(dummy_resource)

    async with aiosqlite.connect(rule_store.db_path) as db:
        await db.execute("UPDATE rule_resources SET source = '{bad-json' WHERE rule_id = 'rule-corrupt'")
        await db.commit()

    with pytest.raises(PepdError) as exc_info:
        await rule_store.get("rule-corrupt")

    assert exc_info.value.error_code == "E9000_INTERNAL_ERROR"
    assert "Data corruption detected" in exc_info.value.message

# 異常系テスト
@pytest.mark.asyncio
async def test_get_operational_error(rule_store):
    """
    DBがロックされている等の理由で OperationalError が発生した場合、
    PepdTemporaryError に変換されるか
    """
    with patch('aiosqlite.connect', side_effect=sqlite3.OperationalError("database is locked")):

        with pytest.raises(PepdTemporaryError) as exc_info:
            await rule_store.get("rule-123")

        assert exc_info.value.error_code == "E9003_DATASTORE_ERROR"
        assert "Database operational error while reading" in exc_info.value.message

# 異常系テスト
@pytest.mark.asyncio
async def test_update_status_operational_error(rule_store):
    """
    ステータス更新時にDBロック等で OperationalError が発生した場合、
    PepdTemporaryError に変換されるか
    """
    with patch('aiosqlite.connect', side_effect=sqlite3.OperationalError("database is locked")):

        with pytest.raises(PepdTemporaryError) as exc_info:
            await rule_store.update_status("rule-123", "FAILED")

        assert exc_info.value.error_code == "E9003_DATASTORE_ERROR"
        assert "Database operational error while updating status" in exc_info.value.message

# 異常系テスト
@pytest.mark.asyncio
async def test_list_rules_operational_error(populated_store):
    """
    ロックエラー時に PepdTemporaryError がスローされるか
    """
    with patch('aiosqlite.Connection.execute', side_effect=sqlite3.OperationalError("database is locked")):
        with pytest.raises(PepdTemporaryError) as exc_info:
            await populated_store.list_rules()
            
    assert "E9003_DATASTORE_ERROR" in exc_info.value.error_code
    assert "operational error" in str(exc_info.value).lower()

