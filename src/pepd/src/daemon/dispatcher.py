import asyncio
import logging

from daemon.interfaces.job_queue import JobQueue
from daemon.interfaces.rule_store import RuleStore
from daemon.interfaces.controller import Controller
from common.exceptions import PepdError
from common.logging import get_async_logger
from common.models import NormalLogEvent

logger = logging.getLogger(__name__)


def _emit_normal_log(level: int, event: NormalLogEvent) -> None:
    """
    通常ログを出力する。
    ロガー未初期化状態での RuntimeError を回避する。
    """
    try:
        get_async_logger().emit_normal(level, event)
    except RuntimeError:
        pass


class Dispatcher:
    """
    適用ジョブキューを監視し、
    タスクを取り出して制御モジュールへ処理を委譲する。
    「リクエスト処理の直列化」のため単一のループで順次処理を行う。
    """

    def __init__(self, queue: JobQueue, store: RuleStore, controller: Controller):
        """
        初期化メソッド。

        Args:
            queue (JobQueue): 適用ジョブキューのインターフェース
            store (RuleStore): ルールストアのインターフェース
            controller (Controller): 制御モジュールのインターフェース
        """
        self.queue = queue
        self.store = store
        self.controller = controller
        self._running = False

    async def start(self) -> None:
        """
        ディスパッチャーのメインループ。
        キャンセルされるか stop() が呼ばれるまで、無限ループでキューを監視し続ける。
        """
        self._running = True
        msg = "Dispatcher loop started. Waiting for jobs..."
        logger.info(msg)
        _emit_normal_log(
            logging.INFO,
            NormalLogEvent(
                signature_id="PEPD-0200",
                name="DispatcherLoopStarted",
                request_id="system",
                message=msg,
                component="Dispatcher",
            ),
        )

        while self._running:
            req_id = "system"
            try:
                fetched = await self.queue.get()

                if not fetched:
                    continue

                rule_resource, job_type = fetched
                rule_id = rule_resource.rule_id
                req_id = rule_resource.rule_request.request_id

                msg = f"Fetched job: rule_id={rule_id}, job_type={job_type}"
                logger.info(msg)
                _emit_normal_log(
                    logging.INFO,
                    NormalLogEvent(
                        signature_id="PEPD-0201",
                        name="JobFetched",
                        request_id=req_id,
                        message=msg,
                        action=job_type,
                        status=rule_resource.status,
                        target_platform=rule_resource.rule_request.target_platform,
                        component="Dispatcher",
                    ),
                )

                if job_type == "CREATE":
                    await self.store.insert(rule_resource)
                    await self.controller.create(rule_resource)

                elif job_type in ("DELETE", "EXPIRE"):
                    await self.controller.delete(rule_resource, job_type=job_type)

                else:
                    msg = f"Unknown job_type '{job_type}' received for rule {rule_id}. Skipping."
                    logger.warning(msg)
                    _emit_normal_log(
                        logging.WARNING,
                        NormalLogEvent(
                            signature_id="PEPD-0202",
                            name="UnknownJobType",
                            request_id=req_id,
                            message=msg,
                            action=job_type,
                            component="Dispatcher",
                        ),
                    )

            except asyncio.CancelledError:
                # デーモン終了時など(安全な終了)
                msg = "Dispatcher loop cancelled. Shutting down..."
                logger.info(msg)
                _emit_normal_log(
                    logging.INFO,
                    NormalLogEvent(
                        signature_id="PEPD-0203",
                        name="DispatcherLoopCancelled",
                        request_id="system",
                        message=msg,
                        component="Dispatcher",
                    ),
                )
                break
            except PepdError as e:
                # PEPD定義エラーの捕捉、処理は継続
                msg = f"PEPD exception during dispatch: {e.message}"
                logger.error(f"PEPD Error during dispatch: {e.message} ({e.error_code})")
                _emit_normal_log(
                    logging.WARNING,
                    NormalLogEvent(
                        signature_id="PEPD-0204",
                        name="DispatchException",
                        request_id=req_id,
                        message=msg,
                        component="Dispatcher",
                    ),
                )
            except Exception as e:
                # 予期せぬ例外でも処理は継続
                msg = f"Unexpected exception in dispatcher loop: {e}"
                logger.error(f"Unexpected error in dispatcher loop: {e}", exc_info=True)
                _emit_normal_log(
                    logging.ERROR,
                    NormalLogEvent(
                        signature_id="PEPD-0205",
                        name="DispatcherUnexpectedException",
                        request_id=req_id,
                        message=msg,
                        component="Dispatcher",
                    ),
                )
                await asyncio.sleep(1)

    def stop(self) -> None:
        """
        ディスパッチャーのループを安全に停止するためのフラグを立てる。
        """
        self._running = False
        msg = "Dispatcher stop requested."
        logger.info(msg)
        _emit_normal_log(
            logging.INFO,
            NormalLogEvent(
                signature_id="PEPD-0206",
                name="DispatcherStopRequested",
                request_id="system",
                message=msg,
                component="Dispatcher",
            ),
        )
