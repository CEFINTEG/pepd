from abc import ABC, abstractmethod

from common.models import RuleRequest, RuleResource, ValidationFormat

class Controller(ABC):
    """
    制御モジュール(論理モジュール)の抽象基底クラス。
    適用ジョブキュー(Dispatcher)から呼び出され、
    ルールの適用、取消、検証を実施する。
    """

    @abstractmethod
    async def create(self, rule_resource: RuleResource) -> None:
        """
        ルールリソースで制御対象基盤にルールを追加する。
        以下の順序で実行されることを想定する:
            1. ルールストアのステータス更新(APPLYING)
            2. 制御対象基盤を操作する(DeviceAdapter)
            3. ルールストアのステータス更新(APPLIED/PARTIAL/FAILED)
            
        Args:
            rule_resource (RuleResource): ルールリソース

        Raises:
            なし: 本メソッド自体は明示的な例外をスローせず、内部で処理を完結させる。
        """
        pass

    @abstractmethod
    async def delete(self, rule_resource: RuleResource, job_type: str) -> None:
        """
        ルールリソースで制御対象基盤のルールを取り消す。
        以下の順序で実行されることを想定する:
            1. ルールストアのステータス更新(APPLYING)
            2. 制御対象基盤を操作する(DeviceAdapter)
            3. ルールストアのステータス更新(EXPIRED/REVOKED)
            
        Args:
            rule_resource (RuleResource): ルールリソース
            job_type (str): キューから渡されたジョブ種別

        Raises:
            なし: 本メソッド自体は明示的な例外をスローせず、内部で処理を完結させる。
        """
        pass

    @abstractmethod
    async def validate(self, rule_request: RuleRequest) -> ValidationFormat:
        """
        ルールリクエストが各基盤に適用可能かどうかの事前検証を行う。
        
        Args:
            rule_request (RuleRequest): ルールリクエスト

        Returns:
            ValidationFormat: 検証結果
            
        Raises:
            なし: 明示的な例外をスローしません。
        """
        pass
