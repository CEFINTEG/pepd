from abc import ABC, abstractmethod
# PGR: P4-24 Tupleは現状使用していないので一旦削除(FIXED)
from typing import Union, Optional
import asyncio
import concurrent.futures

from common.models import RuleRequest, RuleResource

class JobQueue(ABC):
    """適用ジョブキュー(論理モジュール) インターフェース"""

    @abstractmethod
    def put(self, rule_request: RuleRequest, execute_at: str, job_type: str = "CREATE", rule_id: Optional[str] = None) -> str:
        """
        以下の流れでキューにルールリクエストを登録する
        ルールリソースID(rule_id) を生成する
        キューのオブジェクトとしてルールリソース(RuleResource)を生成する
        ルールリソースID(rule_id)をキーとしてルールリソース(RuleResource)登録する

        Args:
            rule_request (RuleRequest): ルールリクエスト
            execute_at (str): 期限、RFC 3339の date-time(YYYY-MM-DDThh:mm:ssZ)形式
            job_type(str): ジョブの種別('CREATE', 'DELETE', 'EXPIRE' など)
            rule_id: ルールID(削除や更新時に指定)

        Returns:
            str: ルールリソースID(rule_id)

        Raises:
            PepdError: execute_at の形式が不正な場合など、パラメータに起因するエラー
            PepdTemporaryError: キューが一杯であり、一時的に登録できない場合
        """
        pass

    @abstractmethod
    def delete_by_key(self, rule_id: str) -> None:
        """
        指定したキーのルールリソース(RuleResource)に削除フラグを立てる
        有効期限更新を登録する前にキュー登録から呼び出される

        Args:
            rule_id (str): ルールID

        Returns:
            なし: 戻り値はありません
        """
        pass

    @abstractmethod
    async def get(self) -> tuple[RuleResource, str]:
        """
        キューからルールリソース(RuleResource)を取得する
        期限が切れたルールリソースを取得できる
        期限が切れたルールリソースがない場合は、処理をブロックする

        Args:
            なし: 引数はありません

        Returns:
            Tuple[RuleResource, str]: 取り出されたルールリソースと、ジョブ種別(job_type)のタプル
        """
        pass

    # PGR: P2-3 型定義を更新(FIXED)
    @abstractmethod
    def get_by_key(self, rule_id: str) -> Union[RuleResource, asyncio.Future[RuleResource], concurrent.futures.Future[RuleResource], None]:
        """
        指定したルールリソースID(rule_id)のルールリソース(RuleResource)を取得する
        ※現状、利用予定はないため削除の可能性あり
        - 外部スレッドから: result = q.get_by_key("key")
        - 同じイベントループから: result = await q.get_by_key("key")

        Args:
            rule_id (str): ルールID

        Returns:
            RuleResource: ルールリソース
        """
        pass
