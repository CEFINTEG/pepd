import asyncio
import heapq
import time
import uuid
import concurrent.futures
from typing import Union, Optional
from datetime import datetime, timezone

from daemon.interfaces.job_queue import JobQueue
from common.models import RuleRequest, RuleResource
from common.exceptions import PepdError, PepdFatalError, PepdTemporaryError

class AsyncDelayQueueWithKey(JobQueue):
    """
    適用ジョブキューの実装クラス
    例外発生時にログは記録しないので、上位層で捕捉してログ出力すること。
    """
    def __init__(self, max_size: int = 10000):
        """
        Args:
            max_size (int): キューの最大保持件数。デフォルト10000。0以下の場合は無制限。
        """
        try:
            self.loop = asyncio.get_running_loop()
        except RuntimeError as e:
            raise PepdFatalError(
                    "Event loop is not running. AsyncDelayQueueWithKey must be initialized within an async context."
            ) from e
        self.max_size = max_size
        self._queue = []
        self._entries = {}
        self._REMOVED = object()
        self._wakeup_event = asyncio.Event()

    def _is_same_loop(self) -> bool:
        """現在の実行コンテキストが、記憶したホームループと同じか判定"""
        try:
            return asyncio.get_running_loop() is self.loop
        except RuntimeError:
            return False

    def _parse_rfc3339_to_timestamp(self, rfc3339_str: str) -> float:
        """
        RFC 3339 形式の文字列を UNIX タイムスタンプに変換する。

        Raises:
            PepdError: 日付文字列のフォーマットが正しくない場合
        """
        try:
            return datetime.fromisoformat(rfc3339_str.replace("Z", "+00:00")).timestamp()
        except (ValueError, TypeError) as e:
            raise PepdError(
                message=f"Invalid execute_at format: '{rfc3339_str}'. Expected RFC 3339 format.",
                error_code="E1001_INVALID_ARGUMENT"
            ) from e

    def _generate_now_rfc3339(self) -> str:
        """
        現在時刻を RFC 3339 形式の文字列で取得する

        Raises:
            PepdError: 日付文字列のフォーマットが正しくない場合
        """
        try:
            # PGR:DY-1 内部処理はすべてマイクロセカンドに統一する(FIXED)
            return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace("+00:00", "Z")
        except Exception as e:
            raise PepdError(
                # PGR:D1-6 f-str中の変数 rfc3339_str が未定義です(FIXED)
                message=f"Unexpected Exception Occurred while generating timestamp.",
                error_code="E1001_INVALID_ARGUMENT"
            ) from e

    def put(self, rule_request: RuleRequest, execute_at: str, job_type: str = "CREATE", rule_id: Optional[str] = None) -> str:
        if self.max_size > 0 and len(self._entries) >= self.max_size:
            raise PepdTemporaryError(
                message="The job queue is currently full. Please try again later.",
                error_code="E9002_QUEUE_FULL"
            )

        # PepdError の可能性あり
        execute_timestamp = self._parse_rfc3339_to_timestamp(execute_at)

        if rule_id is None:
            rule_id = str(uuid.uuid4())

        now_str = self._generate_now_rfc3339()

        rule_resource = RuleResource(
            rule_request=rule_request,
            rule_id=rule_id,
            status="ACCEPTED",
            platform_results=[],
            created_at=now_str,
            updated_at=now_str
        )

        def _do_put():
            if rule_id in self._entries:
                self._entries[rule_id][4] = self._REMOVED
            entry = [execute_timestamp, rule_id, rule_resource, job_type, None]
            self._entries[rule_id] = entry
            heapq.heappush(self._queue, entry)
            self._wakeup_event.set()

        if self._is_same_loop():
            self.loop.call_soon(_do_put)
        else:
            self.loop.call_soon_threadsafe(_do_put)

        return rule_id

    def delete_by_key(self, rule_id: str) -> None:
        def _do_delete():
            if rule_id in self._entries:
                entry = self._entries.pop(rule_id)
                entry[4] = self._REMOVED

        if self._is_same_loop():
            self.loop.call_soon(_do_delete)
        else:
            self.loop.call_soon_threadsafe(_do_delete)

    async def get(self) -> tuple[RuleResource, str]:
        while True:
            if not self._queue:
                self._wakeup_event.clear()
                await self._wakeup_event.wait()
                continue

            execute_timestamp, key, rule_resource, job_type, removed_flag = self._queue[0]

            if removed_flag is self._REMOVED:
                heapq.heappop(self._queue)
                continue

            now = time.time()
            delay = execute_timestamp - now

            if delay <= 0:
                heapq.heappop(self._queue)
                del self._entries[key]
                return rule_resource, job_type

            self._wakeup_event.clear()
            try:
                await asyncio.wait_for(self._wakeup_event.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    def get_by_key(self, rule_id: str) -> Union[RuleResource, asyncio.Future[RuleResource], concurrent.futures.Future[RuleResource], None]:
        def _do_get():
            if rule_id in self._entries:
                entry = self._entries.pop(rule_id)
                entry[4] = self._REMOVED
                rule_resource = entry[2]
                return rule_resource
            return None

        if self._is_same_loop():
            fut = self.loop.create_future()
            def _wrapper():
                try:
                    fut.set_result(_do_get())
                except Exception as e:
                    fut.set_exception(PepdError(f"Failed to get_by_key: {str(e)}"))
            self.loop.call_soon(_wrapper)
            return fut
        else:
            fut = concurrent.futures.Future()
            def _wrapper_ext():
                try:
                    fut.set_result(_do_get())
                except Exception as e:
                    fut.set_exception(PepdError(f"Failed to get_by_key: {str(e)}"))
            self.loop.call_soon_threadsafe(_wrapper_ext)
            return fut.result()
