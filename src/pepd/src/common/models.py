# PGR:D3-4 python3.9系を想定(FIXED)
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, List, Optional
from typing import TypedDict

class EndpointSet:
    """適用対象の通信端点集合をIPで指定するクラス
    Attributes:
        ip_cidrs (list[str]): IPv4/IPv6 CIDR 文字列の配列。通信端点集合を表す
    """
    def __init__(self, ip_cidrs: List[str]):
        """EndpointSetクラスの初期化メソッド
        Args:
            ip_cidrs (list[str]): IPv4/IPv6 CIDR 文字列の配列。通信端点集合を表す
        """
        self.ip_cidrs = ip_cidrs

    # PGR:P2-2 dict形式を明示(FIXED)
    def to_dict(self) -> dict[str, List[str]]:
        """
        JSON レスポンス用に辞書形式へ変換する

        Returns:
            dict[str, List[str]]: "ip_cidrs" をキーとする辞書形式
        """
        return {
            "ip_cidrs": self.ip_cidrs
        }


# PGR:P2-2 TypedDictを使ってRuleRequestの型を定義(FIXED)
class RuleRequestDict(TypedDict):
    """
    制御基盤ルールの型定義

    Attributes:
        request_id (str): 冪等制御用ID、クライアント発行
        direction (str): 制御の向き(ingress または egress)
        action (str): 許可(allow)
        time_end (str): 有効期限、RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式
        source (EndpointSet): 送信元端点集合
        destination (EndpointSet): 受信先元端点集合
        protocol (str): プロトコル(tcp, udp, sctp)
        port (int): ポート番号(1-65535)
        target_platform (str): 制御基盤種別(cilium, nsx, neutron, router)
        platform_extensions (Any): 基盤固有拡張
    """
    request_id: str
    direction: str
    action: str
    time_end: str
    source: dict[str, list[str]]
    destination: dict[str, list[str]]
    protocol: str
    port: int
    target_platform: str
    platform_extensions: Any

class RuleRequest:
    """
    制御基盤のルールを表すクラス

    Attributes:
        request_id (str): 冪等制御用ID、クライアント発行
        direction (str): 制御の向き(ingress または egress)
        action (str): 許可(allow)
        time_end (str): 有効期限、RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式
        source (EndpointSet): 送信元端点集合
        destination (EndpointSet): 受信先元端点集合
        protocol (str): プロトコル(tcp, udp, sctp)
        port (int): ポート番号(1-65535)
        target_platform (str): 制御基盤種別(cilium, nsx, neutron, router)
        platform_extensions (Any): 基盤固有拡張
    """
    def __init__(
        self,
        request_id: str,
        direction: str,
        action: str,
        time_end: str,
        source: 'EndpointSet',
        destination: 'EndpointSet',
        protocol: str,
        port: int,
        target_platform: str,
        platform_extensions: Any
    ):
        """RuleRequestクラスの初期化メソッド
        Args:
            request_id (str): 冪等制御用ID、クライアント発行
            direction (str): 制御の向き(ingress または egress)
            action (str): 許可(allow)
            time_end (str): 有効期限、RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式
            source (EndpointSet): 送信元端点集合
            destination (EndpointSet): 受信先元端点集合
            protocol (str): プロトコル(tcp, udp, sctp)
            port (int): ポート番号(1-65535)
            target_platform (str): 制御基盤種別(cilium, nsx, neutron, router)
            platform_extensions (Any): 基盤固有拡張
        """
        self.request_id = request_id
        self.direction = direction
        self.action = action
        self.time_end = time_end
        self.source = source
        self.destination = destination
        self.protocol = protocol
        self.port = port
        self.target_platform = target_platform
        self.platform_extensions = platform_extensions

    # PGR:PZ-7 関数コメントを追加(FIXED)
    def to_dict(self) -> RuleRequestDict:
        """
        JSON レスポンス用に辞書形式へ変換する

        Returns:
            RuleRequestDict: 以下のキーを持つ辞書形式
                - request_id (str): 冪等制御用ID、クライアント発行
                - direction (str): 制御の向き(ingress または egress)
                - action (str): 許可(allow)
                - time_end (str): 有効期限、RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式
                - source (EndpointSet): 送信元端点集合
                - destination (EndpointSet): 受信先元端点集合
                - protocol (str): プロトコル(tcp, udp, sctp)
                - port (int): ポート番号(1-65535)
                - target_platform (str): 制御基盤種別(cilium, nsx, neutron, router)
                - platform_extensions (Any): 基盤固有拡張
        """
        return {
            "request_id": self.request_id,
            "direction": self.direction,
            "action": self.action,
            "time_end": self.time_end,
            "source": self.source.to_dict(),
            "destination": self.destination.to_dict(),
            "protocol": self.protocol,
            "port": self.port,
            "target_platform": self.target_platform,
            "platform_extensions": self.platform_extensions
        }

# PGR:P2-2 TypedDictを使ってRuleRequestの型を定義(FIXED)
# PGR:PZ-7 コメントを追加(FIXED)
class RuleResourceDict(TypedDict):
    """ルールリソースの型定義
    Attributes:
        rule_request (RuleRequestDict): ルールリクエスト
        rule_id (str): ルールリソースID
        status (str): 全体適用状態
        platform_results (list[str]): 基盤別適用結果
        created_at (str): 作成日時, RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式
        updated_at (str): 更新日時, RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式
    """
    rule_request: RuleRequestDict
    rule_id: str
    status: str
    platform_results: list[str]
    created_at: str
    updated_at: str

class RuleResource:
    """ルールリクエスト要求を処理した結果作成されるリソース
    Attributes:
        rule_request (RuleRequest): ルールリクエスト
        rule_id (str): ルールリソースID
        status (str): 全体適用状態
        
            - 'ACCEPTED': 要求受理済み(未適用)
            - 'APPLYING': 基盤適用中
            - 'APPLIED': 全対象基盤で適用成功
            - 'PARTIAL': ⼀部基盤のみ成功
            - 'FAILED': 全対象基盤で失敗
            - 'EXPIRED': TTL 失効済み
            - 'REVOKED': 明示取消済み
        platform_results (list[str]): 基盤別適用結果
        created_at (str): 作成日時、RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式
        updated_at (str): 更新日時、RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式
    """
    def __init__(
        self,
        rule_request: RuleRequest,
        rule_id: str,
        status: str,
        platform_results: List[str],
        created_at: str,
        updated_at: str
    ):
        """ルールリソースクラスの初期化メソッド
        Args:
            rule_request (RuleRequest): ルールリクエスト
            rule_id (str): ルールリソースID
            status (str): 全体適用状態
                * 'ACCEPTED': 要求受理済み(未適用)
                * 'APPLYING': 基盤適用中
                * 'APPLIED': 全対象基盤で適用成功
                * 'PARTIAL': ⼀部基盤のみ成功
                * 'FAILED': 全対象基盤で失敗
                * 'EXPIRED': TTL 失効済み
                * 'REVOKED': 明示取消済み
            platform_results (list[str]): 基盤別適用結果
            created_at (str): 作成日時、RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式
            updated_at (str): 更新日時、RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式
        """
        self.rule_request = rule_request
        self.rule_id = rule_id
        self.status = status
        self.platform_results = platform_results
        self.created_at = created_at
        self.updated_at = updated_at

    def __lt__(self, other: Any) -> bool:
        """
        RuleResource の大小を比較します。
        Args:
            other (RuleResource): 比較対象のルールリソース
        """
        if isinstance(other, RuleResource):
            return (self.created_at, id(self)) < (other.created_at, id(other))
        return False

    def to_dict(self) -> RuleResourceDict:
        """
        JSON レスポンス用に辞書形式へ変換する

        Returns:
            RuleResourceDict: 以下のキーを持つ辞書形式
                - "rule_request" (dict): ルールリクエスト
                - "rule_id" (str): ルールリソースID
                - "status" (str): 全体適用状態
                - "platform_results" (list[str]): 基盤別適用結果
                - "created_at" (str): 作成日時
                - "updated_at" (str): 更新日時
        """
        return {
            "rule_request": self.rule_request.to_dict(),
            "rule_id": self.rule_id,
            "status": self.status,
            "platform_results": self.platform_results,
            "created_at": self.created_at,
            "updated_at": self.updated_at
        }

class ErrorFormatDict(TypedDict):
    """
    ErrorFormatの辞書型表現を定義するTypeDict

    Attributes:
        code (str): エラーコード
        message (str): エラー詳細
        details (dict): field と reason の辞書
        request_id (str): リクエストID
    """
    code: str
    message: str
    details: dict[str, str]
    request_id: str

class ErrorFormat:
    """エラー情報を戻す時に利用するクラス
    
    Attributes:
        code (str): 以下のいずれかを指定する
            * 'E1001_INVALID_ARGUMENT': 要求形式または値不正(400)
            * 'E1002_MISSING_REQUIRED_FIELD': 必須項目欠落(400)
            * 'E1004_RULE_NOT_FOUND': 対象ルールなし(404)
            * 'E1005_RULE_CONFLICT': ルール重複、競合(409)
            * 'E2001_PLATFORM_ADAPTER_FAILURE': 基盤アダプタ失敗(502)
            * 'E2002_PARTIAL_APPLY': 部分適用発生(207/200)
            * 'E2003_UNSUPPORTED_PLATFORM_FEATURE': 基盤変更不能(422)
            * 'E9000_INTERNAL_ERROR': 内部エラー(500)
        message (str): エラー詳細
        details (dict): field と reason
        request_id (str): リクエストID

    Raises:
        ValueError: 許可されていない(未定義の)エラーコードが指定された場合
    """
    ALLOWED_CODES = {
        'E1001_INVALID_ARGUMENT',
        'E1002_MISSING_REQUIRED_FIELD',
        'E1004_RULE_NOT_FOUND',
        'E1005_RULE_CONFLICT',
        'E2001_PLATFORM_ADAPTER_FAILURE',
        'E2002_PARTIAL_APPLY',
        'E2003_UNSUPPORTED_PLATFORM_FEATURE',
        'E9000_INTERNAL_ERROR'
    }
    def __init__(
        self,
        code: str,
        message: str,
        details: dict[str,str],
        request_id: str
    ):
        # PGR:D8-5 不正なコードが指定された場合の処理追加(FIXED)
        # 最適化オプションによる回避を避けるため raise
        if code not in self.ALLOWED_CODES:
            raise ValueError(f"Invalid error code specified: {code}")

        self.code = code
        self.message = message
        self.details = details
        self.request_id = request_id

    def to_dict(self) -> ErrorFormatDict:
        """
        エラー情報を辞書形式で変換する

        Returns:
            ErrorFormatDict: エラー情報の辞書
            キーは code, message, details, request_id
            - code: エラーコード
            - message: エラー詳細
            - details: field と reason の辞書
            - request_id: リクエストID
         """
        return {
            "code": self.code,
            "message": self.message,
            "details": self.details,
            "request_id": self.request_id
        }


class ValidationFormat:
    """検証結果情報を戻す時に利用するクラス
    
    Attributes:
        valid (bool): 検証結果(true/false)
        errors (list[dict]): code と message。コードはErrorFormatのcodeと同様。
    """
    def __init__(
        self,
        valid: bool,
        errors: list[dict[str, str]],
    ):
        self.valid = valid
        self.errors = errors

    # PGR:P1-1 関数コメント(FIXED)
    def to_dict(self) -> dict[str, bool | list[dict[str, str]]]:
        """
        検証結果情報を辞書形式に変換する

        Returns:
            dict: 検証結果情報の辞書
            キーは valid, errors
            - valid: 検証結果
            - errors: エラー情報のリスト
            エラー情報は, code と messageからなる辞書。
            コード(code)はErrorFormatのcodeと同様。
        """
        return {
            "valid": self.valid,
            "errors": self.errors
        }

@dataclass
class CefLogEvent:
    """
    CEFログイベントの基底クラス。

    CEFヘッダおよびExtension部に共通して含まれる必須・任意項目を管理します。

    Attributes:
        signature_id (str): イベント固有の識別子
        name (str): イベントの名称
        request_id (str): 追跡用の要求識別子
        message (str): イベントを説明する補足メッセージ
        action (Optional[str]): 操作種別
        status (Optional[str]): 適用状態
        target_platform (Optional[str]): 適用先の基盤名
        error_code (Optional[str]): エラー発生時の障害識別コード
    """
    signature_id: str
    name: str
    request_id: str
    message: str
    action: Optional[str] = None
    status: Optional[str] = None
    target_platform: Optional[str] = None
    error_code: Optional[str] = None
    # PGR:P1-1 関数コメントがなかったので追加しました(FIXED)
    def to_dict(self) -> dict[str,str]:
        """
        ログイベントのデータを辞書型に変換します。
        CEFフォーマットの仕様上、未設定（None）の項目は出力対象から除外する。

        Returns:
            dict: None の値を除外したイベントデータの辞書
        """
        return {k: v for k, v in asdict(self).items() if v is not None}

@dataclass
class NormalLogEvent(CefLogEvent):
    """
    通常ログ用のイベントデータ構造。

    デーモン内部処理や基盤適用処理など、システム動作用のログ情報を保持する。

    Attributes:
        duration_ms (Optional[int]): 処理にかかった時間(ミリ秒)
        component (Optional[str]): ログを出力したコンポーネント名
    """
    duration_ms: Optional[int] = None
    component: Optional[str] = None

@dataclass
class AuditLogEvent(CefLogEvent):
    """
    監査ログ用のイベントデータ構造。

    変更系API(Create/Delete/UpdateExpiry)の監査証跡として、
    責任追跡に必要な詳細情報を保持する。

    Attributes:
        actor (str): 要求主体となる利用者IDまたは呼出元識別子
        rule_id (str): 対象となるルールの識別子
        result (str): 処理結果
    """
    actor: str = ""
    rule_id: str = ""
    result: str = ""
