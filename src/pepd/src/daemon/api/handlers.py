#import uuid
import logging
import ipaddress
import re
from datetime import datetime, timezone
from typing import Tuple, Dict, Any, List, Optional, Mapping

from common.logging import get_async_logger
from common.models import RuleRequest, EndpointSet, ErrorFormat, ValidationFormat, NormalLogEvent, AuditLogEvent
#from common.exceptions import PepdError
from daemon.interfaces.controller import Controller
from daemon.interfaces.job_queue import JobQueue
from daemon.interfaces.rule_store import RuleStore

logger = logging.getLogger(__name__)

# グローバルインスタンス
job_queue: Optional[JobQueue] = None
rule_store: Optional[RuleStore] = None
controller: Optional[Controller] = None

# 入力チェック - UUIDv4 形式(8-4-4-4-12桁の小文字16進数)の正規表現パターン
RULE_ID_PATTERN = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

def _now_rfc3339() -> str:  # FIXME: 共通化
    """
    現在日時を RFC 3339 形式で取得する

    Returns:
        str: RFC 3339 形式の日時文字列
    """
    dt = datetime.now(timezone.utc)
    return dt.isoformat(timespec='microseconds').replace("+00:00", "Z")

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

def _validate_rule_id(rule_id: str) -> Optional[ErrorFormat]:
    """
    パスパラメータの rule_id が正しいフォーマットか検証する。

    Args:
        rule_id (str): 検証対象のルールリソースID

    Returns:
        Optional[ErrorFormat]: フォーマット不正の場合は ErrorFormat、正常な場合は None
    """
    if not RULE_ID_PATTERN.match(rule_id):
        return ErrorFormat(
            code="E1001_INVALID_ARGUMENT",
            message=f"Invalid rule_id format: '{rule_id}'",
            details={"rule_id": "Must be UUIDv4"},
            request_id=""
        )
    return None


def _validate_rule_request_dict(data: dict[str, Any]) -> Optional[ErrorFormat]:
    """
    受信した JSON リクエスト(認可ルール作成 / 適用前検証)の入力値を検証する。

    Args:
        data (dict[str, Any]): リクエストデータ

    Returns:
        Optional[ErrorFormat]: 入力不備がある場合は ErrorFormat、問題ない場合は None
    """
    request_id = str(data.get("request_id", ""))
    details: Dict[str, str] = {}

    # 必須
    required_fields = [
        "request_id", "direction", "action", "time_end",
        "source", "destination", "protocol", "port", "target_platform"
    ]
    for field in required_fields:
        if field not in data or data[field] is None:
            return ErrorFormat(
                code="E1002_MISSING_REQUIRED_FIELD",
                message=f"Missing required field: '{field}'",
                details={"field": field, "reason": "Field is required"},
                request_id=request_id
            )

    # direction, action, target_platform, protocol
    if data["direction"] not in ("ingress", "egress"):
        details["direction"] = "Must be 'ingress' or 'egress'"

    if data["action"] not in ("allow",):
        details["action"] = "Must be 'allow'"

    if data["target_platform"] not in ("cilium", "nsx", "neutron", "router"):
        details["target_platform"] = "Must be 'cilium', 'nsx', 'neutron', 'router'"

    if data["protocol"] not in ("tcp", "udp", "sctp"):
        details["protocol"] = "Must be 'tcp', 'udp', 'sctp'"

    # port
    try:
        port = int(data["port"])
        if not (1 <= port <= 65535):
            details["port"] = "Port must be an integer between 1 and 65535"
    except (ValueError, TypeError):
        details["port"] = "Port must be a valid integer"

    # time_end
    try:
        time_end_str = str(data["time_end"]).replace("Z", "+00:00")
        dt_end = datetime.fromisoformat(time_end_str)
        if dt_end <= datetime.now(timezone.utc):
            details["time_end"] = "Must be a future datetime"
    except (ValueError, TypeError):
        details["time_end"] = "Must be a valid RFC 3339 datetime string"

    # source, destination
    for endpoint_key in ("source", "destination"):
        endpoint_data = data.get(endpoint_key, {})
        if not isinstance(endpoint_data, dict) or "ip_cidrs" not in endpoint_data:
            details[endpoint_key] = "Must be an object containing 'ip_cidrs' list"
            continue

        cidrs = endpoint_data.get("ip_cidrs", [])
        if not isinstance(cidrs, list):
            details[f"{endpoint_key}.ip_cidrs"] = "Must be a list of CIDR strings"
            continue

        for cidr in cidrs:
            try:
                ipaddress.ip_network(cidr, strict=False)
            except ValueError:
                details[f"{endpoint_key}.ip_cidrs"] = f"Invalid IP/CIDR format: '{cidr}'"

    if details:
        return ErrorFormat(
            code="E1001_INVALID_ARGUMENT",
            message="Input validation failed",
            details=details,
            request_id=request_id
        )

    return None

# utility
def _dict_to_rule_request(data: dict[str, Any]) -> RuleRequest:
    """
    受信した JSON dict から RuleRequest オブジェクトを構築する

    Args:
        data (dict[str, Any]): リクエストデータ。以下のキーを含む
            - request_id (str): クライアント発行の冪等制御用ID
            - direction (str): 制御の向き
            - action (str): 制御アクション
            - time_end (str): 有効期限
            - source (dict): 送信元端点集合
            - destination (dict): 宛先端点集合
            - protocol (str): プロトコル
            - port (int): ポート番号
            - target_platform (str): 制御対象基盤
            - platform_extensions (dict, optional): 基盤固有拡張パラメータ

    Returns:
        RuleRequest: リクエストデータから構築したルールリクエストオブジェクト
    """
    source_cidrs = data.get("source", {}).get("ip_cidrs", [])
    dest_cidrs = data.get("destination", {}).get("ip_cidrs", [])

    return RuleRequest(
        request_id=data["request_id"],
        direction=data["direction"],
        action=data["action"],
        time_end=data["time_end"],
        source=EndpointSet(source_cidrs),
        destination=EndpointSet(dest_cidrs),
        protocol=data["protocol"],
        port=int(data["port"]),
        target_platform=data["target_platform"],
        platform_extensions=data.get("platform_extensions", {})
    )


# API

# 認可ルール作成
async def post_rules(body: dict[str, Any]) -> Tuple[Mapping[str, Any], int]:
    """
    「アクセス制御要求機能」の「構成要求モジュール」から要求を受領する。
    ルールリクエスト(RuleRequest)を生成し、受領日時とともにキューに登録する

    Args:
        body (dict[str, Any]): リクエストデータ。以下のキーを含む辞書。
            - request_id (str): クライアント発行の冪等制御用ID
            - direction (str): 制御の向き
            - action (str): 制御アクション
            - time_end (str): 有効期限
            - source (dict): 送信元端点集合
            - destination (dict): 宛先端点集合
            - protocol (str): プロトコル
            - port (int): ポート番号
            - target_platform (str): 制御対象基盤
            - platform_extensions (dict, optional): 基盤固有拡張パラメータ

    Returns:
        Tuple[Mapping[str, Any], int]: レスポンスデータと HTTP ステータスコード
            - 202 (Accepted): 要求受理成功。rule_id, request_id, status, target_platform を返却
            - 400 (Bad Request): 入力チェックエラー。ErrorFormat を返却
            - 500 (Internal Server Error): 内部処理エラー。ErrorFormat を返却
    """
    req_id = str(body.get("request_id", "")) if isinstance(body, dict) else ""
    try:
        val_error = _validate_rule_request_dict(body)
        if val_error:
            warn_msg = f"Validation failed: {val_error.details}"
            logger.warning(warn_msg)
            _emit_normal_log(
                logging.WARNING,
                NormalLogEvent(
                    signature_id="PEPD-1001",
                    name="RuleCreateRejected",
                    request_id=req_id,
                    message=warn_msg,
                    action="CREATE",
                    status="REJECTED",
                    error_code=val_error.code,
                    component="Handlers",
                ),
            )
            _emit_audit_log(
                logging.WARNING,
                AuditLogEvent(
                    signature_id="PEPD-1001",
                    name="RuleCreateRejected",
                    request_id=req_id,
                    message="Validation failed for rule creation",
                    action="CREATE",
                    status="REJECTED",
                    error_code=val_error.code,
                    actor="api_client",
                    rule_id="",
                    result="FAILURE",
                ),
            )
            return val_error.to_dict(), 400

        rule_req = _dict_to_rule_request(body)
        now_str = _now_rfc3339()

        rule_id = job_queue.put(rule_req, execute_at=now_str, job_type="CREATE")

        dbg_msg = f"Accepted rule creation. Assigned rule_id: {rule_id}"
        logger.debug(dbg_msg)
        _emit_normal_log(
            logging.DEBUG,
            NormalLogEvent(
                signature_id="PEPD-1000",
                name="RuleCreateAccepted",
                request_id=rule_req.request_id,
                message=dbg_msg,
                action="CREATE",
                status="ACCEPTED",
                target_platform=rule_req.target_platform,
                component="Handlers",
            ),
        )
        _emit_audit_log(
            logging.INFO,
            AuditLogEvent(
                signature_id="PEPD-1000",
                name="RuleCreateAccepted",
                request_id=rule_req.request_id,
                message="Accepted rule creation request",
                action="CREATE",
                status="ACCEPTED",
                target_platform=rule_req.target_platform,
                actor="api_client",
                rule_id=rule_id,
                result="SUCCESS",
            ),
        )

        response_data = {
            "rule_id": rule_id,
            "request_id": rule_req.request_id,
            "status": "ACCEPTED",
            "target_platform": rule_req.target_platform
        }
        
        return response_data, 202
    except Exception as e:
        logger.error(f"Error in post_rules: {e}", exc_info=True)
        _emit_normal_log(
            logging.ERROR,
            NormalLogEvent(
                signature_id="PEPD-1999",
                name="RuleCreateException",
                request_id=req_id,
                message=f"Exception in post_rules: {e}",
                action="CREATE",
                component="Handlers",
            ),
        )
        _emit_audit_log(
            logging.ERROR,
            AuditLogEvent(
                signature_id="PEPD-1999",
                name="RuleCreateError",
                request_id=req_id,
                message=str(e),
                action="CREATE",
                error_code="E9000_INTERNAL_ERROR",
                actor="api_client",
                rule_id="",
                result="FAILURE",
            ),
        )
        err = ErrorFormat("E9000_INTERNAL_ERROR", str(e), {}, req_id)
        return err.to_dict(), 500


# 認可ルール取消
async def delete_rules(rule_id: str) -> Tuple[Mapping[str, Any], int]:
    """
    「アクセス制御要求機能」の「構成要求モジュール」から要求を受領する。
    ルールリクエスト(RuleRequest)を生成し、受領日時とともにキューに登録する

    Args:
        rule_id (str): 取消対象のルールリソースID

    Returns:
        Tuple[Mapping[str, Any], int]: レスポンスデータと HTTP ステータスコード
            - 202 (Accepted): 要求受理成功。rule_id, request_id, status を返却
            - 400 (Bad Request): rule_id のフォーマット不正。ErrorFormat を返却
            - 404 (Not Found): 指定された rule_id が存在しない場合。ErrorFormat を返却
            - 500 (Internal Server Error): 内部処理エラー。ErrorFormat を返却
    """
    try:
        id_err = _validate_rule_id(rule_id)
        if id_err:
            _emit_audit_log(
                logging.WARNING,
                AuditLogEvent(
                    signature_id="PEPD-2001",
                    name="RuleDeleteRejected",
                    request_id="",
                    message=id_err.message,
                    action="DELETE",
                    status="REJECTED",
                    error_code=id_err.code,
                    actor="api_client",
                    rule_id=rule_id,
                    result="FAILURE",
                ),
            )
            return id_err.to_dict(), 400

        current_resource = await rule_store.get(rule_id)
        if not current_resource:
            err = ErrorFormat("E1004_RULE_NOT_FOUND", f"Rule {rule_id} not found", {}, "")
            _emit_audit_log(
                logging.WARNING,
                AuditLogEvent(
                    signature_id="PEPD-2004",
                    name="RuleDeleteNotFound",
                    request_id="",
                    message=err.message,
                    action="DELETE",
                    status="REJECTED",
                    error_code=err.code,
                    actor="api_client",
                    rule_id=rule_id,
                    result="FAILURE",
                ),
            )
            return err.to_dict(), 404

        now_str = _now_rfc3339()
        job_queue.put(current_resource.rule_request, execute_at=now_str, job_type="DELETE", rule_id=rule_id)

        dbg_msg = f"Accepted rule deletion request for {rule_id}"
        logger.debug(dbg_msg)
        _emit_normal_log(
            logging.DEBUG,
            NormalLogEvent(
                signature_id="PEPD-2000",
                name="RuleDeleteAccepted",
                request_id=current_resource.rule_request.request_id,
                message=dbg_msg,
                action="DELETE",
                status="ACCEPTED",
                target_platform=current_resource.rule_request.target_platform,
                component="Handlers",
            ),
        )
        _emit_audit_log(
            logging.INFO,
            AuditLogEvent(
                signature_id="PEPD-2000",
                name="RuleDeleteAccepted",
                request_id=current_resource.rule_request.request_id,
                message=dbg_msg,
                action="DELETE",
                status="ACCEPTED",
                target_platform=current_resource.rule_request.target_platform,
                actor="api_client",
                rule_id=rule_id,
                result="SUCCESS",
            ),
        )

        response_data = {
            "rule_id": rule_id,
            "request_id": current_resource.rule_request.request_id,
            "status": "ACCEPTED",
        }

        return response_data, 202

    except Exception as e:
        logger.error(f"Error in delete_rules: {e}", exc_info=True)
        _emit_normal_log(
            logging.ERROR,
            NormalLogEvent(
                signature_id="PEPD-2999",
                name="RuleDeleteException",
                request_id="",
                message=f"Exception in delete_rules: {e}",
                action="DELETE",
                component="Handlers",
            ),
        )
        _emit_audit_log(
            logging.ERROR,
            AuditLogEvent(
                signature_id="PEPD-2999",
                name="RuleDeleteError",
                request_id="",
                message=str(e),
                action="DELETE",
                error_code="E9000_INTERNAL_ERROR",
                actor="api_client",
                rule_id=rule_id,
                result="FAILURE",
            ),
        )
        err = ErrorFormat("E9000_INTERNAL_ERROR", str(e), {}, "")
        return err.to_dict(), 500


# 認可ルール取得
async def get_rules(rule_id: str) -> Tuple[Mapping[str, Any], int]:
    """
    「アクセス制御要求機能」の「構成要求モジュール」から要求を受領する。
    「ルールストアモジュール」からルールを取得して成功のレスポンスを戻す

    Args:
        rule_id (str): ルールリソースID

    Returns:
        Tuple[Mapping[str, Any], int]: レスポンスデータと HTTP ステータスコード
            - 200 (OK): 取得成功。RuleResource 辞書を返却
            - 400 (Bad Request): rule_id のフォーマット不正。ErrorFormat を返却
            - 404 (Not Found): 指定された rule_id が存在しない場合。ErrorFormat を返却
            - 500 (Internal Server Error): 内部処理エラー。ErrorFormat を返却
    """
    try:
        id_err = _validate_rule_id(rule_id)
        if id_err:
            return id_err.to_dict(), 400

        rule_resource = await rule_store.get(rule_id)
        if not rule_resource:
            err = ErrorFormat("E1004_RULE_NOT_FOUND", f"Rule {rule_id} not found", {}, "")
            return err.to_dict(), 404

        return rule_resource.to_dict(), 200

    except Exception as e:
        logger.error(f"Error in get_rules: {e}", exc_info=True)
        _emit_normal_log(
            logging.ERROR,
            NormalLogEvent(
                signature_id="PEPD-5999",
                name="RuleGetException",
                request_id="",
                message=f"Exception in get_rules: {e}",
                action="GET",
                component="Handlers",
            ),
        )
        err = ErrorFormat("E9000_INTERNAL_ERROR", str(e), {}, "")
        return err.to_dict(), 500

# 認可ルール一覧取得
async def get_list_rules(
    status: Optional[str] = None,
    target_platform: Optional[str] = None,
    page: int = 1,
    page_size: int = 10
) -> Tuple[List[Mapping[str, Any]], int]:
    """
    「アクセス制御要求機能」の「構成要求モジュール」から要求を受領する。
    「ルールストアモジュール」からルールを取得して成功のレスポンスを戻す

    Args:
        status (Optional[str]): フィルタ対象のステータス(省略時は全件対象)
        target_platform (Optional[str]): フィルタ対象の制御基盤種別(省略時は全件対象)
        page (int): ページ番号
        page_size (int): 1ページあたりの取得件数

    Returns:
        Tuple[List[Mapping[str, Any]], int]: レスポンス配列と HTTP ステータスコード
            - 200 (OK): 取得成功。RuleResource 辞書のリストを返却(0件時は空のリスト)。
            - 400 (Bad Request): ページネーション指定不正。ErrorFormat のリストを返却
            - 500 (Internal Server Error): 内部処理エラー。ErrorFormat のリストを返却
    """
    try:
        if page < 1 or page_size < 1:
            err = ErrorFormat(
                "E1001_INVALID_ARGUMENT", 
                "page and page_size must be >= 1", 
                {}, 
                ""
            )
            return [err.to_dict()], 400

        resources = await rule_store.list_rules(
            status=status,
            target_platform=target_platform,
            page=page,
            page_size=page_size
        )
        
        return [r.to_dict() for r in resources], 200

    except Exception as e:
        logger.error(f"Error in get_list_rules: {e}", exc_info=True)
        _emit_normal_log(
            logging.ERROR,
            NormalLogEvent(
                signature_id="PEPD-5998",
                name="RuleListException",
                request_id="",
                message=f"Exception in get_list_rules: {e}",
                action="LIST",
                component="Handlers",
            ),
        )
        err = ErrorFormat("E9000_INTERNAL_ERROR", str(e), {}, "")
        return [err.to_dict()], 500

# 有効期限更新
async def patch_rules(rule_id: str, body: dict[str, Any]) -> Tuple[Mapping[str, Any], int]:
    """
    「アクセス制御要求機能」の「構成要求モジュール」から要求を受領する。
    ルールリクエスト(RuleRequest)を生成し、受領日時とともにキューに登録する

    Args:
        rule_id (str): ルールリソースID
        body (dict[str, Any]): リクエストデータ。以下のキーを含む辞書。
            - request_id (str): 冪等制御用ID(クライアント発行)
            - time_end (str): 新しい有効期限 (RFC 3339 date-time 形式)

    Returns:
        Tuple[Mapping[str, Any], int]: レスポンスデータと HTTP ステータスコード
            - 202 (Accepted): 更新受理成功。rule_id, status, time_end を返却
            - 400 (Bad Request): 入力値または日時条件の不正。ErrorFormat を返却
            - 404 (Not Found): 指定された rule_id が存在しない場合。ErrorFormat を返却
            - 500 (Internal Server Error): 内部処理エラー。ErrorFormat を返却
    """
    req_id = str(body.get("request_id") or "") if isinstance(body, dict) else ""
    try:
        id_err = _validate_rule_id(rule_id)
        if id_err:
            _emit_audit_log(
                logging.WARNING,
                AuditLogEvent(
                    signature_id="PEPD-3001",
                    name="RuleUpdateExpiryRejected",
                    request_id=req_id,
                    message=id_err.message,
                    action="UPDATE_EXPIRY",
                    status="REJECTED",
                    error_code=id_err.code,
                    actor="api_client",
                    rule_id=rule_id,
                    result="FAILURE",
                ),
            )
            return id_err.to_dict(), 400

        if "time_end" not in body:
            err = ErrorFormat("E1002_MISSING_REQUIRED_FIELD", "Missing 'time_end'", {}, "")
            _emit_audit_log(
                logging.WARNING,
                AuditLogEvent(
                    signature_id="PEPD-3002",
                    name="RuleUpdateExpiryRejected",
                    request_id=req_id,
                    message=err.message,
                    action="UPDATE_EXPIRY",
                    status="REJECTED",
                    error_code=err.code,
                    actor="api_client",
                    rule_id=rule_id,
                    result="FAILURE",
                ),
            )
            return err.to_dict(), 400

        current_resource = await rule_store.get(rule_id)
        if not current_resource:
            err = ErrorFormat("E1004_RULE_NOT_FOUND", f"Rule {rule_id} not found", {}, "")
            _emit_audit_log(
                logging.WARNING,
                AuditLogEvent(
                    signature_id="PEPD-3004",
                    name="RuleUpdateExpiryNotFound",
                    request_id=req_id,
                    message=err.message,
                    action="UPDATE_EXPIRY",
                    status="REJECTED",
                    error_code=err.code,
                    actor="api_client",
                    rule_id=rule_id,
                    result="FAILURE",
                ),
            )
            return err.to_dict(), 404

        new_time_end = body["time_end"]

        # 日時フォーマットチェック
        try:
            if new_time_end is None:
               raise ValueError("time_end is None")

            new_dt_end = datetime.fromisoformat(str(new_time_end).replace("Z", "+00:00"))

            # 未来時刻チェック
            if new_dt_end <= datetime.now(timezone.utc):
                err = ErrorFormat("E1001_INVALID_ARGUMENT", "time_end must be in the future", {}, "")
                _emit_audit_log(
                    logging.WARNING,
                    AuditLogEvent(
                        signature_id="PEPD-3001",
                        name="RuleUpdateExpiryRejected",
                        request_id=req_id,
                        message=err.message,
                        action="UPDATE_EXPIRY",
                        status="REJECTED",
                        error_code=err.code,
                        actor="api_client",
                        rule_id=rule_id,
                        result="FAILURE",
                    ),
                )
                return err.to_dict(), 400
            # 現在の time_end より未来か
            current_dt_end = datetime.fromisoformat(str(current_resource.rule_request.time_end).replace("Z", "+00:00"))
            if new_dt_end <= current_dt_end:
                err = ErrorFormat("E1001_INVALID_ARGUMENT", "time_end must be extended", {}, "")
                _emit_audit_log(
                    logging.WARNING,
                    AuditLogEvent(
                        signature_id="PEPD-3001",
                        name="RuleUpdateExpiryRejected",
                        request_id=req_id,
                        message=err.message,
                        action="UPDATE_EXPIRY",
                        status="REJECTED",
                        error_code=err.code,
                        actor="api_client",
                        rule_id=rule_id,
                        result="FAILURE",
                    ),
                )
                return err.to_dict(), 400
        except (ValueError, TypeError):
            err = ErrorFormat("E1001_INVALID_ARGUMENT", "Invalid time_end format", {}, "")
            _emit_audit_log(
                logging.WARNING,
                AuditLogEvent(
                    signature_id="PEPD-3001",
                    name="RuleUpdateExpiryRejected",
                    request_id=req_id,
                    message=err.message,
                    action="UPDATE_EXPIRY",
                    status="REJECTED",
                    error_code=err.code,
                    actor="api_client",
                    rule_id=rule_id,
                    result="FAILURE",
                ),
            )
            return err.to_dict(), 400

        await rule_store.update_time_end(rule_id, new_time_end)
        current_resource.rule_request.time_end = new_time_end

        job_queue.delete_by_key(rule_id)
        job_queue.put(current_resource.rule_request, execute_at=new_time_end, job_type="EXPIRE", rule_id=rule_id)

        dbg_msg = f"Updated expiry for rule {rule_id} to {new_time_end}"
        logger.debug(dbg_msg)
        _emit_normal_log(
            logging.DEBUG,
            NormalLogEvent(
                signature_id="PEPD-3000",
                name="RuleUpdateExpiryAccepted",
                request_id=req_id or current_resource.rule_request.request_id,
                message=dbg_msg,
                action="UPDATE_EXPIRY",
                status="ACCEPTED",
                target_platform=current_resource.rule_request.target_platform,
                component="Handlers",
            ),
        )
        _emit_audit_log(
            logging.INFO,
            AuditLogEvent(
                signature_id="PEPD-3000",
                name="RuleUpdateExpiryAccepted",
                request_id=req_id,
                message=f"Updated expiry to {new_time_end}",
                action="UPDATE_EXPIRY",
                status="ACCEPTED",
                target_platform=current_resource.rule_request.target_platform,
                actor="api_client",
                rule_id=rule_id,
                result="SUCCESS",
            ),
        )

        response_data = {
            "rule_id": rule_id,
            "status": "ACCEPTED",
            "time_end": new_time_end
        }
        return response_data, 202

    except Exception as e:
        logger.error(f"Error in patch_rules: {e}", exc_info=True)
        _emit_normal_log(
            logging.ERROR,
            NormalLogEvent(
                signature_id="PEPD-3999",
                name="RuleUpdateExpiryException",
                request_id=req_id,
                message=f"Exception in patch_rules: {e}",
                action="UPDATE_EXPIRY",
                component="Handlers",
            ),
        )
        _emit_audit_log(
            logging.ERROR,
            AuditLogEvent(
                signature_id="PEPD-3999",
                name="RuleUpdateExpiryError",
                request_id=req_id,
                message=str(e),
                action="UPDATE_EXPIRY",
                error_code="E9000_INTERNAL_ERROR",
                actor="api_client",
                rule_id=rule_id,
                result="FAILURE",
            ),
        )
        err = ErrorFormat("E9000_INTERNAL_ERROR", str(e), {}, "")
        return err.to_dict(), 500


# 適用状態取得
async def get_rules_status(rule_id: str) -> Tuple[Mapping[str, Any], int]:
    """
    「アクセス制御要求機能」の「構成要求モジュール」から要求を受領する。
    「ルールストアモジュール」からルールを取得して成功のレスポンスを返却する

    Args:
        rule_id (str): 状態取得対象のルールリソースID

    Returns:
        Tuple[Mapping[str, Any], int]: レスポンスデータと HTTP ステータスコード
            - 200 (OK): 取得成功(status が 'PARTIAL' 以外の場合)。RuleResource を返却
            - 207 (Multi-Status): 一部適用状態(status が 'PARTIAL' の場合)。RuleResource 辞書を返却
            - 400 (Bad Request): rule_id のフォーマット不正。ErrorFormat を返却
            - 404 (Not Found): 指定された rule_id が存在しない場合。ErrorFormat を返却
            - 500 (Internal Server Error): 内部処理エラー。ErrorFormat を返却
    """
    try:
        id_err = _validate_rule_id(rule_id)
        if id_err:
            return id_err.to_dict(), 400

        rule_resource = await rule_store.get(rule_id)
        if not rule_resource:
            err = ErrorFormat("E1004_RULE_NOT_FOUND", f"Rule {rule_id} not found", {}, "")
            return err.to_dict(), 404

        status_code = 207 if rule_resource.status == "PARTIAL" else 200
        return rule_resource.to_dict(), status_code

    except Exception as e:
        logger.error(f"Error in get_rules_status: {e}", exc_info=True)
        _emit_normal_log(
            logging.ERROR,
            NormalLogEvent(
                signature_id="PEPD-5997",
                name="RuleStatusException",
                request_id="",
                message=f"Exception in get_rules_status: {e}",
                action="STATUS",
                component="Handlers",
            ),
        )
        err = ErrorFormat("E9000_INTERNAL_ERROR", str(e), {}, "")
        return err.to_dict(), 500


# 認可ルール適用前検証
async def post_validate_rules(body: dict[str, Any])  -> Tuple[Mapping[str, Any], int]:
    """
    「アクセス制御要求機能」の「構成要求モジュール」から要求を受領する。
    スキーマ検証、競合検証を行い、基盤変換可能性をチェックした結果を戻す

    Args:
        data (dict[str, Any]): リクエストデータ。以下のキーを含む
            - request_id (str): クライアント発行の冪等制御用ID
            - direction (str): 制御の向き
            - action (str): 制御アクション
            - time_end (str): 有効期限
            - source (dict): 送信元端点集合
            - destination (dict): 宛先端点集合
            - protocol (str): プロトコル
            - port (int): ポート番号
            - target_platform (str): 制御対象基盤
            - platform_extensions (dict, optional): 基盤固有拡張パラメータ

    Returns:
        Tuple[Mapping[str, Any], int]: レスポンスデータと HTTP ステータスコード
            - 200 (OK): 検証処理完了。ValidationFormat を返却
            - 400 (Bad Request): 入力チェックエラー。ErrorFormat を返却
            - 500 (Internal Server Error): 内部処理エラー。ErrorFormat を返却
    """
    req_id = str(body.get("request_id", "")) if isinstance(body, dict) else ""
    try:
        val_error = _validate_rule_request_dict(body)
        if val_error:
            return val_error.to_dict(), 400

        rule_req = _dict_to_rule_request(body)

        val_result: ValidationFormat = await controller.validate(rule_req)
        return val_result.to_dict(), 200

    except Exception as e:
        logger.error(f"Error in post_validate_rules: {e}", exc_info=True)
        _emit_normal_log(
            logging.ERROR,
            NormalLogEvent(
                signature_id="PEPD-4999",
                name="RuleValidateException",
                request_id=req_id,
                message=f"Exception in post_validate_rules: {e}",
                action="VALIDATE",
                component="Handlers",
            ),
        )
        err = ErrorFormat("E9000_INTERNAL_ERROR", str(e), {}, req_id)
        return err.to_dict(), 500
