import json
import sqlite3
import aiosqlite
from datetime import datetime, timezone
from typing import List, Optional

from daemon.interfaces.rule_store import RuleStore
from common.models import RuleRequest, RuleResource, EndpointSet
from common.exceptions import PepdError, PepdTemporaryError

class RuleStoreImpl(RuleStore):
    """
    ルールストアの SQLLite の実装クラス
    例外発生時にログは記録しないので、上位層で捕捉してログ出力すること。
    """

    def __init__(self, db_path: str):
        """
        初期化メソッド

        Args:
            db_path (str): SQLite データベースファイルのパス
        """
        self.db_path = db_path

    async def init_db(self):
        """
        データベースの初期化とWALモードを有効化する
        アプリケーション起動時に一度呼び出されることを想定
        """
        async with aiosqlite.connect(self.db_path, timeout=30.0) as db:
            # WALモードの有効化 (INSERT/SELECTのロック競合を回避)
            await db.execute("PRAGMA journal_mode=WAL;")
            await db.execute("PRAGMA synchronous=NORMAL;")
            await db.execute("PRAGMA busy_timeout=30000;")

            # テーブル作成
            await db.execute("""
                CREATE TABLE IF NOT EXISTS rule_resources (
                    request_id TEXT PRIMARY KEY,
                    direction TEXT CHECK(direction IN ('ingress', 'egress')),
                    action TEXT,
                    time_end TEXT,
                    source TEXT,
                    destination TEXT,
                    protocol TEXT CHECK(protocol IN ('tcp', 'udp', 'sctp')),
                    port INTEGER CHECK(port BETWEEN 1 AND 65535),
                    target_platform TEXT,
                    platform_extensions TEXT,
                    rule_id TEXT UNIQUE,
                    status TEXT,
                    platform_results TEXT,
                    created_at TEXT,
                    updated_at TEXT
                );
            """)
            await db.commit()

    def _now_rfc3339(self) -> str:  # FIXME: 共通化
        """現在時刻を RFC 3339 形式で取得します。"""
        # PGR:DY-1 内部処理はすべてマイクロセカンドに統一する(FIXED)
        return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace("+00:00", "Z")

    def _row_to_rule_resource(self, row: sqlite3.Row) -> RuleResource:
        """
        DBの行データから RuleResource オブジェクトを復元する。

        Args:
            row (sqlite3.Row): データベースから取得した1行分のデータ

        Returns:
            RuleResource: 復元されたルールリソースのインスタンス

        Raises:
            PepdError: JSON文字列の破損等により、データのパースに失敗した場合
        """
        try:
            source_ips = json.loads(row["source"]) if row["source"] else []
            dest_ips = json.loads(row["destination"]) if row["destination"] else []
            platform_exts = json.loads(row["platform_extensions"]) if row["platform_extensions"] else {}
            platform_results = json.loads(row["platform_results"]) if row["platform_results"] else []
        except (json.JSONDecodeError, TypeError) as e:
            rule_id = row["rule_id"] if "rule_id" in row.keys() else "UNKNOWN"
            raise PepdError(f"Data corruption detected for rule_id {rule_id}: {e}", "E9000_INTERNAL_ERROR") from e

        rule_request = RuleRequest(
            request_id=row["request_id"],
            direction=row["direction"],
            action=row["action"],
            time_end=row["time_end"],
            source=EndpointSet(ip_cidrs=source_ips),
            destination=EndpointSet(ip_cidrs=dest_ips),
            protocol=row["protocol"],
            port=row["port"],
            target_platform=row["target_platform"],
            platform_extensions=platform_exts
        )

        return RuleResource(
            rule_request=rule_request,
            rule_id=row["rule_id"],
            status=row["status"],
            platform_results=platform_results,
            created_at=row["created_at"],
            updated_at=row["updated_at"]
        )

    async def get(self, rule_id: str) -> Optional[RuleResource]:
        """
        ルールストアから、指定されたルールIDに一致する単一のルールを取得する。

        Args:
            rule_id (str): 取得対象のルールリソースID

        Returns:
            Optional[RuleResource]: 取得したルール情報。該当するルールが存在しない場合は None を返す。

        Raises:
            PepdTemporaryError: DBのロック競合など、一時的な問題で読み取りに失敗した場合
            PepdError: データの破損や、その他の致命的なDBエラーが発生した場合
        """
        query = "SELECT * FROM rule_resources WHERE rule_id = ?"
        try:
            async with aiosqlite.connect(self.db_path, timeout=30.0) as db:
                await db.execute("PRAGMA busy_timeout=30000;")
                db.row_factory = aiosqlite.Row
                # PGR: DB-8 他の関数と同様にquery変数を使うべきかと思います(FIXED)
                async with db.execute(query, (rule_id,)) as cursor:
                    row = await cursor.fetchone()
                    if row:
                        return self._row_to_rule_resource(row)
                    if not row:
                        return None

                    try:
                        source_ips = json.loads(row["source"]) if row["source"] else []
                        dest_ips = json.loads(row["destination"]) if row["destination"] else []
                        platform_exts = json.loads(row["platform_extensions"]) if row["platform_extensions"] else None
                        platform_results = json.loads(row["platform_results"]) if row["platform_results"] else []
                    except (json.JSONDecodeError, TypeError) as e:
                            raise PepdError(f"Data corruption detected for rule_id {rule_id}: {e}", "E9000_INTERNAL_ERROR") from e

                    rule_request = RuleRequest(
                        request_id=row["request_id"],
                        direction=row["direction"],
                        action=row["action"],
                        time_end=row["time_end"],
                        source=EndpointSet(ip_cidrs=source_ips),
                        destination=EndpointSet(ip_cidrs=dest_ips),
                        protocol=row["protocol"],
                        port=row["port"],
                        target_platform=row["target_platform"],
                        platform_extensions=platform_exts
                    )

                    return RuleResource(
                        rule_request=rule_request,
                        rule_id=row["rule_id"],
                        status=row["status"],
                        platform_results=platform_results,
                        created_at=row["created_at"],
                        updated_at=row["updated_at"]
                    )
        except sqlite3.OperationalError as e:
            # ロックなどの一時的なDBエラー
            raise PepdTemporaryError(f"Database operational error while reading: {e}", "E9003_DATASTORE_ERROR") from e
        except sqlite3.Error as e:
            # その他の致命的なDBエラー
            raise PepdError(f"Database error while reading: {e}", "E9003_DATASTORE_ERROR") from e

        # PGR: P4-15 ここには来ない、私は入れない方ですが assert をいれておきます(FIXED)
        assert False, "Unreachable code path in validate"

    async def list_rules(
        self,
        status: Optional[str] = None,
        target_platform: Optional[str] = None,
        page: int = 1,
        page_size: int = 10
    ) -> List[RuleResource]:
        """
        ルールストアから指定した条件でルール一覧を取得する。
        結果はルール作成日時の降順でソートされて返却される。

        Args:
            status (Optional[str]): 絞り込み条件とするステータス
            target_platform (Optional[str]): 絞り込み条件とする対象基盤
            page (int): 取得するページ番号(1以上の整数、デフォルト: 1)
            page_size (int): 1ページあたりの最大取得件数(デフォルト: 10)

        Returns:
            List[RuleResource]: 条件に合致したルールリソースのリスト。合致するデータが存在しない場合は空のリストを返す。

        Raises:
            PepdTemporaryError: DBのロック競合など、一時的な問題で読み取りに失敗した場合
            PepdError: データの破損や、その他の致命的なDBエラーが発生した場合
        """
        offset = (page - 1) * page_size
        
        query = "SELECT * FROM rule_resources WHERE 1=1"
        params = []

        if status:
            query += " AND status = ?"
            params.append(status)
        
        if target_platform:
            query += " AND target_platform = ?"
            params.append(target_platform)

        query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([page_size, offset])
        
        results = []
        try:
            async with aiosqlite.connect(self.db_path, timeout=30.0) as db:
                await db.execute("PRAGMA busy_timeout=30000;")
                db.row_factory = aiosqlite.Row
                async with db.execute(query, tuple(params)) as cursor:
                    async for row in cursor:
                        results.append(self._row_to_rule_resource(row))
        except sqlite3.OperationalError as e:
            # ロックなどの一時的なDBエラー
            raise PepdTemporaryError(f"Database operational error while reading: {e}", "E9003_DATASTORE_ERROR") from e
        except sqlite3.Error as e:
            # その他の致命的なDBエラー
            raise PepdError(f"Database error while reading: {e}", "E9003_DATASTORE_ERROR") from e

        return results

    # PGR: P4-16 関数, メソッドコメントを更新(FIXED)
    async def insert(self, rule_resource: RuleResource) -> None:
        """
        ルールストアにルールを追加する

        Args:
            rule_resource (RuleResource): 追加するルール

        Raises:
            PepdError: UNIQUE制約違反などsqlite3.Errorを変換
            PepdTemporaryError: sqlite3.OperationalErrorを変換
        """

        req = rule_resource.rule_request

        source_json = json.dumps(req.source.ip_cidrs)
        dest_json = json.dumps(req.destination.ip_cidrs)
        ext_json = json.dumps(req.platform_extensions)
        results_json = json.dumps(rule_resource.platform_results)

        query = """
            INSERT INTO rule_resources (
                request_id, direction, action, time_end, source, destination,
                protocol, port, target_platform, platform_extensions,
                rule_id, status, platform_results, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            req.request_id,
            req.direction,
            req.action,
            req.time_end,
            source_json,
            dest_json,
            req.protocol,
            req.port,
            req.target_platform,
            ext_json,
            rule_resource.rule_id,
            rule_resource.status,
            results_json,
            rule_resource.created_at,
            rule_resource.updated_at
        )

        try:
            async with aiosqlite.connect(self.db_path, timeout=30.0) as db:
                await db.execute("PRAGMA busy_timeout=30000;")
                await db.execute("PRAGMA synchronous=NORMAL;")
                await db.execute(query, params)
                await db.commit()
        except sqlite3.IntegrityError as e:
            # UNIQUE制約違反など
            raise PepdError(f"Database integrity error: {e}", "E9003_DATASTORE_ERROR") from e
        except sqlite3.OperationalError as e:
            raise PepdTemporaryError(f"Database operational error while writing: {e}", "E9003_DATASTORE_ERROR") from e
        except sqlite3.Error as e:
            raise PepdError(f"Database error while writing: {e}", "E9003_DATASTORE_ERROR") from e

        # PGR: P4-15 戻り値に None をかいているので、明に return は書かないことにします(FIXED)

    # PGR: P4-16 関数, メソッドコメントを更新(FIXED)
    async def update_time_end(self, rule_id: str, time_end: str) -> None:
        """
        認可ルール有効期限の更新

        Args:
            rule_id (str): 更新対象認可ルールの識別子
            time_end (str): 更新(延長)する有効期限

        Raises:
            PepdTemporaryError: sqlite3.OperationalErrorを変換
            PepdError: sqlite3.Errorを変換
        """
        now_str = self._now_rfc3339()
        query = """
            UPDATE rule_resources
            SET time_end = ?, updated_at = ?
            WHERE rule_id = ?
        """

        try:
            async with aiosqlite.connect(self.db_path, timeout=30.0) as db:
                await db.execute("PRAGMA busy_timeout=30000;")
                await db.execute("PRAGMA synchronous=NORMAL;")
                await db.execute(query, (time_end, now_str, rule_id))
                await db.commit()
        except sqlite3.OperationalError as e:
            raise PepdTemporaryError(f"Database operational error while updating: {e}", "E9003_DATASTORE_ERROR") from e
        except sqlite3.Error as e:
            raise PepdError(f"Database error while updating: {e}", "E9003_DATASTORE_ERROR") from e

        # PGR: P4-15 戻り値に None をかいているので、明に return は書かないことにします(FIXED)

    # PGR: P4-16 関数, メソッドコメントを更新(FIXED)
    async def update_status(self, rule_id: str, status: str) -> None:
        """
        認可状態を更新

        Args:
            rule_id (str): 更新対象認可ルールの識別子
            status (str): 更新(延長)する状態(設定する更新後の状態)

        Raises:
            PepdTemporaryError: sqlite3.OperationalErrorを変換
            PepdError: sqlite3.Errorを変換
        """
        now_str = self._now_rfc3339()
        query = """
            UPDATE rule_resources SET status = ?, updated_at = ?  WHERE rule_id = ?
        """

        try:
            async with aiosqlite.connect(self.db_path, timeout=30.0) as db:
                await db.execute("PRAGMA busy_timeout=30000;")
                await db.execute("PRAGMA synchronous=NORMAL;")
                await db.execute(query, (status, now_str, rule_id))
                await db.commit()
        except sqlite3.OperationalError as e:
            raise PepdTemporaryError(f"Database operational error while updating status: {e}", "E9003_DATASTORE_ERROR") from e
        except sqlite3.Error as e:
            raise PepdError(f"Database error while updating status: {e}", "E9003_DATASTORE_ERROR") from e

        # PGR: P4-15 戻り値に None をかいているので、明に return は書かないことにします(FIXED)

