#import os
import json
import urllib.request
import urllib.error
import urllib.parse
from flask import current_app
from typing import Tuple, Dict, Any, Optional

class ConfigRequester:
    """
    外部から受け付けた要求を、制御機能(デーモン)のAPIへ転送するクラス。
    """
    def __init__(self):
        pass

    @property
    def daemon_url(self) -> str:
        # PGR: D1-6 current_appが未定義です(FIXED)
        return current_app.config.get("DAEMON_URL", "http://localhost:18080")

    def _request(self, method: str, path: str, data: Optional[dict[str, Any]] = None, query: Optional[dict[str, Any]] = None) -> Tuple[Any, int]:
        """HTTPリクエストを送信する共通メソッド"""
        url = f"{self.daemon_url}{path}"
        
        # クエリパラメータ(None の値は除外)
        if query:
            query_params = {k: v for k, v in query.items() if v is not None}
            if query_params:
                url = f"{url}?{urllib.parse.urlencode(query_params)}"

        headers = {'Content-Type': 'application/json'}
        body = json.dumps(data).encode('utf-8') if data else None

        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                res_body = response.read().decode('utf-8')
                return json.loads(res_body) if res_body else {}, response.status
                
        except urllib.error.HTTPError as e:
            # エラーレスポンスの場合
            res_body = e.read().decode('utf-8')
            try:
                return json.loads(res_body), e.code
            except json.JSONDecodeError:
                err = {"code": "E9000_INTERNAL_ERROR", "message": res_body, "details": {}, "request_id": ""}
                return err, e.code
                
        except urllib.error.URLError as e:
            # 接続拒否など、デーモンが落ちている場合
            err = {
                "code": "E2001_PLATFORM_ADAPTER_FAILURE", 
                "message": f"Failed to connect to daemon: {e.reason}", 
                "details": {}, 
                "request_id": ""
            }
            return err, 502

    def post_rules(self, body: dict[str, Any]) -> Tuple[Dict[str, Any], int]:
        return self._request("POST", "/rules", data=body)

    def delete_rules(self, rule_id: str) -> Tuple[Dict[str, Any], int]:
        return self._request("DELETE", f"/rules/{rule_id}")

    def get_rules(self, rule_id: str) -> Tuple[Dict[str, Any], int]:
        return self._request("GET", f"/rules/{rule_id}")

    def get_list_rules(self, status: Optional[str] = None, target_platform: Optional[str] = None, page: int = 1, page_size: int = 10) -> Tuple[Any, int]:
        query = {"status": status, "target_platform": target_platform, "page": page, "page_size": page_size}
        return self._request("GET", "/rules", query=query)

    def patch_rules(self, rule_id: str, body: dict[str, Any]) -> Tuple[Dict[str, Any], int]:
        return self._request("PATCH", f"/rules/{rule_id}/expiry", data=body)

    def get_rules_status(self, rule_id: str) -> Tuple[Dict[str, Any], int]:
        return self._request("GET", f"/rules/{rule_id}/status")

    def post_validate_rules(self, body: dict[str, Any]) -> Tuple[Dict[str, Any], int]:
        return self._request("POST", "/rules/validate", data=body)
