from abc import ABC, abstractmethod
from typing import Any

from common.models import RuleRequest, RuleResource, ValidationFormat

class DeviceAdapter(ABC):
    """
    対象の制御基盤ごとの差異を吸収し、
    共通の操作を提供する Adapter パターンの抽象基底クラス。
    """

    @abstractmethod
    async def init(self, config: Any) -> None:
        """
        初期化処理を行う。
        
        Args:
            config (Any): 機器接続等のための構成情報(DeviceConfig)

        Raises:
            DeviceInitialConfigurationError: 機器に接続できないなど問題が発生した場合
        """
        pass

    @abstractmethod
    async def connect(self) -> None:
        """
        機器に接続する。接続が必要な機器のみ処理を実装する。
        
        Raises:
            DeviceInitialConfigurationError: 機器に接続できないなど問題が発生した場合
        """
        pass

    @abstractmethod
    async def disconnect(self) -> None:
        """
        機器から切断する。切断が必要な機器のみ処理を実装する。
        
        Raises:
            DeviceInitialConfigurationError: 機器の切断処理に失敗した場合
        """
        pass

    @abstractmethod
    async def set_config(self, rule_resource: RuleResource, operation: str = "CREATE") -> None:
        """
        機器に対してルールリソースの設定を適用（または削除）する。
        
        Args:
            rule_resource(RuleResource): 適用・削除対象のルールリソース
            operation: 操作内容(CREATE, DELETE)

        Raises:
            DeviceConfigurationError: 機器がエラーを返してきた場合
            DeviceInitialConfigurationError: 機器に接続できないなど問題が発生した場合
        """
        pass

    @abstractmethod
    async def validate(self, rule_request: RuleRequest) -> ValidationFormat:
        """
        対象機器の仕様に照らし合わせ、ルールリクエストが正しいかどうか検証する。
        
        Args:
            rule_request (RuleRequest): ルールリクエスト

        Returns:
            ValidationFormat: 検証結果 (valid とエラー内容のリストを含む)
        """
        pass

    @abstractmethod
    async def apply_default_policy(self, default_action: str) -> None:
        """
        対象機器に対してデフォルトポリシー(allow/deny)を設定する。
        デーモン起動時に1度だけ呼ばれることを想定。

        Args:
            default_action (str): 'allow' または 'deny'

        Raises:
            DeviceInitialConfigurationError: 機器に接続できないなど問題が発生した場合
            DeviceConfigurationError: 機器がエラーを返してきた場合
        """
        pass


class DeviceAdapterFactory(ABC):
    """
    Abstract Factory パターン。
    ターゲットプラットフォーム文字列に応じて、適切な DeviceAdapter のインスタンスを生成する。
    """
   
    # PGR: PZ-6 asyncをつける必要(FIXED)
    @abstractmethod
    async def create_adapter(self, target_platform: str) -> DeviceAdapter:
        """
        指定されたプラットフォーム種別に対応するアダプターを生成・返却する。
        
        Args:
            target_platform (str): 制御基盤種別
            
        Returns:
            DeviceAdapter: 対応するプラットフォーム用のアダプターインスタンス
            
        Raises:
            PepdFatalError: 未対応の target_platform が指定された場合
        """
        pass
