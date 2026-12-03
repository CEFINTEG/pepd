from abc import ABC, abstractmethod
from typing import List, Optional

from common.models import RuleResource

class RuleStore(ABC):
    """
    ルールストア(論理モジュール)の抽象インターフェース。
    
    テーブル構造(rule_resources)
    request_id(PK),
    direction,
    action,
    time_end,
    source,
    destination,
    protocol,
    port,
    target_platform,
    platform_extensions,
    rule_id(UNIQUE),
    status,
    platform_results,
    created_at,
    updated_at
    """

    @abstractmethod
    async def get(self, rule_id: str) -> Optional[RuleResource]:
        """
        ルールストアからルールIDで単一のルールを取得して戻す。

        Args:
            rule_id (str): ルールID

        Returns:
            Optional[RuleResource]: ルール情報。存在しない場合は None

        Raises:
            PepdTemporaryError: DBロックなど一時的な問題で読み取れない場合
            PepdError: データの破損など予期せぬエラーが発生した場合
        """
        pass

    @abstractmethod
    async def list_rules(
        self,
        status: Optional[str] = None,
        target_platform: Optional[str] = None,
        page: int = 1,
        page_size: int = 10
    ) -> List[RuleResource]:
        """
        ルールストアから指定した条件でルールを取得して戻す。
        並び順はルール作成日時の降順

        Args:
            status (str, optional): ステータス
            target_platform (str, optional): 対象基盤
            page (int): 取得するページ番号 (1以上の整数)
            page_size (int): 1ページあたりの取得件数
        Returns:
            List[RuleResource]: 取得したルールのリスト
        """
        pass

    @abstractmethod
    async def insert(self, rule_resource: RuleResource) -> None:
        """
        ルールストアにルールリソースを登録する。

        Args:
            rule_resource (RuleResource): ルールリソース

        Returns:
            None: 戻り値はありません。

        Raises:
            PepdTemporaryError: DBロックなど一時的な問題で書き込めない場合
            PepdError: 登録データの制約違反など予期せぬエラーが発生した場合
        """
        pass

    @abstractmethod
    async def update_time_end(self, rule_id: str, time_end: str) -> None:
        """
        指定したルールストアIDのルールの有効期限を更新する。

        Args:
            rule_id (str): ルールリソースID
            time_end (str): 有効期限、RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式

        Returns:
            None: 戻り値はありません。

        Raises:
            PepdTemporaryError: DBロックなど一時的な問題で書き込めない場合
            PepdError: 予期せぬエラーが発生した場合
        """
        pass

    @abstractmethod
    async def update_status(self, rule_id: str, status: str) -> None:
        """
        指定したルールIDのステータスを更新する。

        Args:
            rule_id (str): ルールリソースID
            status (str): 新しいステータス('APPLYING', 'APPLIED', 'FAILED', 'EXPIRED' など)

        Raises:
            PepdTemporaryError: DBロックなど一時的な問題で書き込めない場合
            PepdError: 予期せぬエラーが発生した場合
        """
        pass
