import logging
import time
# PGR: PZ-qa このインポート文要ります?(FIXED)
#import asyncio
from datetime import datetime, timezone, timedelta

from daemon.interfaces.controller import Controller
from daemon.interfaces.rule_store import RuleStore
from daemon.interfaces.job_queue import JobQueue
from daemon.interfaces.device_adapter import DeviceAdapterFactory
from common.models import RuleRequest, RuleResource, ValidationFormat, NormalLogEvent, AuditLogEvent
from common.exceptions import DeviceConfigurationError, DeviceInitialConfigurationError, PepdError
from common.logging import get_async_logger

logger = logging.getLogger(__name__)


def _emit_normal_log(level: int, event: NormalLogEvent) -> None:
    """
    通常ログを出力する。
    ロガー未初期化状態での RuntimeError を回避する。

    Args:
        level (int): ログ出力レベル
        event (NormalLogEvent): 出力する通常ログイベント
    """
    try:
        get_async_logger().emit_normal(level, event)
    except RuntimeError:
        pass


def _emit_audit_log(level: int, event: AuditLogEvent) -> None:
    """
    監査ログを出力する。
    ロガー未初期化状態での RuntimeError を回避する。

    Args:
        level (int): ログ出力レベル
        event (AuditLogEvent): 出力する監査ログイベント
    """
    try:
        get_async_logger().emit_audit(level, event)
    except RuntimeError:
        pass


class ControllerImpl(Controller):
    """
    制御モジュールの実装クラス。
    Abstract Factory を用いて機器固有のアダプターを生成し操作を委譲する。
    """

    def __init__(self, rule_store: RuleStore, job_queue: JobQueue, adapter_factory: DeviceAdapterFactory):
        """
        Args:
            rule_store (RuleStore): ルールストア（ステータス更新用）
            job_queue (JobQueue): キュー（取消ジョブの登録用）
            adapter_factory (DeviceAdapterFactory): 機器アダプター生成ファクトリ
        """
        self.rule_store = rule_store
        self.job_queue = job_queue
        self.adapter_factory = adapter_factory

    def _get_future_rfc3339(self, seconds: int) -> str:  # FIXME: 共通化
        """指定秒数後の時刻を RFC 3339 形式で取得する"""
        dt = datetime.now(timezone.utc) + timedelta(seconds=seconds)
        # PGR:DY-1 内部処理はすべてマイクロセカンドに統一する(FIXED)
        return dt.isoformat(timespec='microseconds').replace("+00:00", "Z")

    # PGR: P4-16 関数, メソッドコメントを更新(FIXED)
    async def create(self, rule_resource: RuleResource) -> None:
        """認可ルール作成
        Args:
            rule_resource (RuleResource): 作成する認可ルール
        """
        rule_id = rule_resource.rule_id
        req_id = rule_resource.rule_request.request_id
        start_time = time.monotonic()
        target_platform = rule_resource.rule_request.target_platform

        # ルールストアのステータス更新(APPLYING)
        await self.rule_store.update_status(rule_id, "APPLYING")

        adapter = None
        # PGR: PZ-Z: レビュー後コードで FAILED で追加していました(FIXED)
        # APPLYINGのほうが適切なのでレビュー結果を反映しました。
        final_status = "APPLYING"
        error_code = None
        error_msg = ""


        try:
            # 制御対象基盤操作
            # PGR: PZ-6 create_adapterを非同期関数とするならawaitをつける必要(FIXED)
            adapter = await self.adapter_factory.create_adapter(target_platform)
            await adapter.connect()
            await adapter.set_config(rule_resource, operation="CREATE")

            final_status = "APPLIED"
            logger.info(f"Successfully applied rule {rule_id} to {target_platform}")

        except (DeviceConfigurationError, DeviceInitialConfigurationError) as e:
            logger.error(f"Failed to apply rule {rule_id} to {target_platform}: {e.message}")
            final_status = "FAILED"
            error_code = e.error_code
            error_msg = e.message
        except PepdError as e:
            logger.error(f"Internal error while applying rule {rule_id}: {e.message}")
            final_status = "FAILED"
            error_code = e.error_code
            error_msg = e.message
        except Exception as e:
            logger.error(f"Unexpected error while applying rule {rule_id}: {e}")
            final_status = "FAILED"
            error_code = "E9000_INTERNAL_ERROR"
            error_msg = str(e)
        finally:
            if adapter:
                try:
                    await adapter.disconnect()
                except Exception as e:
                    warn_msg = f"Disconnect warning for rule {rule_id}: {e}"
                    logger.warning(f"Error during disconnect for rule {rule_id}: {e}")
                    _emit_normal_log(
                        logging.WARNING,
                        NormalLogEvent(
                            signature_id="PEPD-1102",
                            name="RuleApplyDisconnectWarning",
                            request_id=req_id,
                            message=warn_msg,
                            action="CREATE",
                            target_platform=target_platform,
                            component="Controller",
                        ),
                    )

            # 先にルールストアのステータス更新(APPLIED/PARTIAL/FAILED)を完了させる
            await self.rule_store.update_status(rule_id, final_status)

            # ルールの有効期限を期限として適用ジョブキューへの登録(期限切れ用)
            # APPLIED になった後に EXPIRE ジョブを登録する
            if final_status == "APPLIED":
                self.job_queue.put(
                    rule_resource.rule_request,
                    rule_resource.rule_request.time_end,
                    job_type="EXPIRE",
                    rule_id=rule_id
                )

            # 通常ログ・監査ログの出力
            duration_ms = int((time.monotonic() - start_time) * 1000)
            is_applied = final_status == "APPLIED"
            log_level = logging.INFO if is_applied else logging.ERROR
            sig_id = "PEPD-1100" if is_applied else "PEPD-1101"
            event_name = "RuleApplyCompleted" if is_applied else "RuleApplyFailed"
            msg = (
                f"Applied rule {rule_id}"
                if is_applied
                else f"Failed to apply rule {rule_id}: {error_msg}"
            )

            _emit_normal_log(
                log_level,
                NormalLogEvent(
                    signature_id=sig_id,
                    name=event_name,
                    request_id=req_id,
                    message=msg,
                    action="CREATE",
                    status=final_status,
                    target_platform=target_platform,
                    error_code=error_code,
                    duration_ms=duration_ms,
                    component="Controller",
                ),
            )
            _emit_audit_log(
                log_level,
                AuditLogEvent(
                    signature_id=sig_id,
                    name=event_name,
                    request_id=req_id,
                    message=msg,
                    action="CREATE",
                    status=final_status,
                    target_platform=target_platform,
                    error_code=error_code,
                    actor="system",
                    rule_id=rule_id,
                    result="SUCCESS" if is_applied else "FAILURE",
                ),
            )

    # PGR: P4-16 関数, メソッドコメントを更新(FIXED)
    async def delete(self, rule_resource: RuleResource, job_type: str) -> None:
        """
        認可ルール取消

        Args:
            rule_resource (RuleResource): 取消対象ルール
            job_type (str): ジョブの種別('CREATE', 'DELETE', 'EXPIRE' など)
        """
        rule_id = rule_resource.rule_id
        req_id = rule_resource.rule_request.request_id
        target_platform = rule_resource.rule_request.target_platform
        start_time = time.monotonic()

        # ルールストアのステータス確認
        current_resource = await self.rule_store.get(rule_id)
        if not current_resource:
            msg = f"Rule {rule_id} not found for deletion."
            logger.warning(msg)
            _emit_normal_log(
                logging.WARNING,
                NormalLogEvent(
                    signature_id="PEPD-2102",
                    name="RuleDeleteTargetNotFound",
                    request_id=req_id,
                    message=msg,
                    action=job_type,
                    target_platform=target_platform,
                    component="Controller",
                ),
            )
            return

        status = current_resource.status

        # 状態分岐
        if status in ("EXPIRED", "REVOKED", "FAILED"):
            msg = f"Rule {rule_id} is already {status}. Skip deletion."
            logger.info(msg)
            _emit_normal_log(
                logging.INFO,
                NormalLogEvent(
                    signature_id="PEPD-2103",
                    name="RuleDeleteSkipped",
                    request_id=req_id,
                    message=msg,
                    action=job_type,
                    status=status,
                    target_platform=target_platform,
                    component="Controller",
                ),
            )
            return

        elif status in ("ACCEPTED", "APPLYING", "PARTIAL"):
            # まだ適用中などの場合、キューに再登録
            retry_time = self._get_future_rfc3339(seconds=5)
            self.job_queue.put(rule_resource.rule_request, retry_time, job_type=job_type, rule_id=rule_id)
            msg = f"Rule {rule_id} is {status}. Re-queued for deletion at {retry_time}."
            logger.info(msg)
            _emit_normal_log(
                logging.INFO,
                NormalLogEvent(
                    signature_id="PEPD-2104",
                    name="RuleDeleteRequeued",
                    request_id=req_id,
                    message=msg,
                    action=job_type,
                    status=status,
                    target_platform=target_platform,
                    component="Controller",
                ),
            )
            return

        elif status == "APPLIED":
            # ステータス更新(APPLYING)
            await self.rule_store.update_status(rule_id, "APPLYING")

            adapter = None

            # PGR: PZ-Z: adapterの初期化をしているのでコード記述の一貫性のために(FIXED)
            final_status = "APPLYING"
            error_code = None
            error_msg = ""

            try:
                # PGR: PZ-6 create_adapterを非同期関数とするならawaitをつける必要(FIXED)
                adapter = await self.adapter_factory.create_adapter(target_platform)
                await adapter.connect()
                await adapter.set_config(rule_resource, operation="DELETE")

                final_status = "REVOKED" if job_type == "DELETE" else "EXPIRED"
                logger.info(f"Successfully deleted rule {rule_id} from {target_platform}")
            except Exception as e:
                logger.error(f"Failed to delete rule {rule_id}: {e}")
                final_status = "FAILED"
                error_code = getattr(e, "error_code", "E2001_PLATFORM_ADAPTER_FAILURE")
                error_msg = str(e)
            finally:
                if adapter:
                    try:
                        await adapter.disconnect()
                    except Exception:
                        pass

                # ステータス更新 (EXPIRED/REVOKED/FAILED)
                await self.rule_store.update_status(rule_id, final_status)

                # 通常ログ・監査ログの出力
                duration_ms = int((time.monotonic() - start_time) * 1000)
                is_ok = final_status in ("REVOKED", "EXPIRED")
                log_level = logging.INFO if is_ok else logging.ERROR
                sig_id = "PEPD-2100" if is_ok else "PEPD-2101"
                event_name = "RuleDeleteCompleted" if is_ok else "RuleDeleteFailed"
                msg = (
                    f"Deleted rule {rule_id} ({final_status})"
                    if is_ok
                    else f"Failed to delete rule {rule_id}: {error_msg}"
                )

                _emit_normal_log(
                    log_level,
                    NormalLogEvent(
                        signature_id=sig_id,
                        name=event_name,
                        request_id=req_id,
                        message=msg,
                        action=job_type,
                        status=final_status,
                        target_platform=target_platform,
                        error_code=error_code,
                        duration_ms=duration_ms,
                        component="Controller",
                    ),
                )
                _emit_audit_log(
                    log_level,
                    AuditLogEvent(
                        signature_id=sig_id,
                        name=event_name,
                        request_id=req_id,
                        message=msg,
                        action=job_type,
                        status=final_status,
                        target_platform=target_platform,
                        error_code=error_code,
                        actor="api_client" if job_type == "DELETE" else "system_timer",
                        rule_id=rule_id,
                        result="SUCCESS" if is_ok else "FAILURE",
                    ),
                )

    # PGR: P4-16 関数, メソッドコメントを更新(FIXED)
    async def validate(self, rule_request: RuleRequest) -> ValidationFormat:
        """
        認可ルール検証

        Args:
            rule_request (RuleRequest): 検証対象ルール

        Returns:
            ValidationFormat: 検証結果
        """
        # PGR: P4-15 処理の流れを追跡可能なようコメント追加(FIXED)
        # 操作対象基盤取得
        target_platform = rule_request.target_platform
        adapter = None
        try:
            # PGR: P4-15 処理の流れを追跡可能なようコメント追加(FIXED)

            # 操作基盤に応じたアダプタ操作を取得し, 検証を委譲, 結果を待ち受け
            # PGR: PZ-6 create_adapterを非同期関数とするならawaitをつける必要(FIXED)
            adapter = await self.adapter_factory.create_adapter(target_platform)
            await adapter.connect()
            return await adapter.validate(rule_request)
        # PGR: P4-19 処理の流れを追跡可能なようコメント追加(FIXED)
        except Exception as e:  # 検証失敗時は, 検証結果を返却
            msg = f"Validation failed for platform {target_platform}: {e}"
            logger.error(msg)
            _emit_normal_log(
                logging.WARNING,
                NormalLogEvent(
                    signature_id="PEPD-4001",
                    name="RuleValidationRejected",
                    request_id=rule_request.request_id,
                    message=msg,
                    action="VALIDATE",
                    target_platform=target_platform,
                    component="Controller",
                ),
            )
            return ValidationFormat(
                valid=False,
                errors=[{"code": "E2001_PLATFORM_ADAPTER_FAILURE", "message": str(e)}]
            )
        finally:
            if adapter:
                try:
                    await adapter.disconnect()
                except Exception:
                    pass

        # PGR: P4-15 ここには来ない、私は入れない方ですが assert をいれておきます(FIXED)
        assert False, "Unreachable code path in validate"
