import os
#import sys
#import yaml
from flask import Flask, jsonify, request

from gunicorn.app.base import BaseApplication

from api.routes.rules import rules_bp
from common.exceptions import PepdError
from common.config import PepdConfig, parse_args_and_load_config
from typing import Any, Optional

def create_app(conf: PepdConfig) -> Flask:
    """
    Flaskアプリケーション(アクセス制御要求機能)を構築するファクトリ関数
    """
    app = Flask(__name__)

    # Flaskの設定にバックエンドのURLを保存しておく
    app.config["DAEMON_URL"] = f"http://{conf.uvicorn_bind_address}:{conf.uvicorn_port}"

    app.register_blueprint(rules_bp, url_prefix="/api/v1")

    def _extract_request_id() -> str:
        """リクエストから request_id を安全に抽出する"""
        if request.is_json:
            try:
                payload = request.get_json(silent=True)
                if payload and isinstance(payload, dict):
                    return payload.get("request_id", "")
            except Exception:
                pass
        return ""

    # グローバルなエラーハンドラ
    @app.errorhandler(PepdError)
    def handle_pepd_error(error: PepdError):
        """PepdError基底クラスの例外を捕捉してJSONレスポンスを返す"""
        app.logger.error(f"Unexpected PepdError occurred: {error}", exc_info=True)
        # PepdError は500固定、詳細情報は返さない
        response = {
            "code": "E9000_INTERNAL_ERROR",
            "message": str(error),
            "details": {},
            "request_id": _extract_request_id()
        }
        return jsonify(response), 500

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        """予期せぬ例外の捕捉(発生しない想定)"""
        app.logger.error(f"Unexpected error occurred: {error}", exc_info=True)
        # 予期せぬ例外は500固定、詳細情報は返さない
        response = {
            "code": "E9000_INTERNAL_ERROR",
            "message": "An unexpected error occurred.",
            "details": {},
            "request_id": _extract_request_id()
        }
        return jsonify(response), 500

    return app

class GunicornWrapper(BaseApplication):
    """
    Gunicorn を Python スクリプトから起動するためのラッパークラス
    """
    def __init__(self, app: Flask, gunicorn_options: Optional[dict[str, Any]] = None):
        self.options = gunicorn_options or {}
        self.application = app
        super().__init__()

    def load_config(self):
        """辞書で渡されたオプションを Gunicorn の設定に反映する"""
        config = {key: value for key, value in self.options.items()
                  if key in self.cfg.settings and value is not None}
        for key, value in config.items():
            self.cfg.set(key.lower(), value)

    def load(self):
        """実行対象の Flask アプリケーションを返す"""
        return self.application

if __name__ == '__main__':
    conf = parse_args_and_load_config()

    os.environ["PEPD_CONFIG_PATH"] = conf.config_path
    app = create_app(conf)

    options = {
        "bind": f"{conf.bind_address}:{conf.port}",
        "workers": conf.worker_threads,
        "threads": 2,
    }

    print(f"Starting Gunicorn server for PEPD Frontend API on {options['bind']}...")
    
    GunicornWrapper(app, options).run()
