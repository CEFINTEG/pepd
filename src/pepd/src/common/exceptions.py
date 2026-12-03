class PepdError(Exception):
    """
    pepd アプリケーションの独自例外の基底クラス。
    
    すべての独自例外はこのクラスを継承する。
    例外のメッセージとエラーコードを保持します。
    
    Attributes:
        message (str): エラーの詳細な説明
        error_code (str, optional): エラーフォーマットに指定されるコード
    """
    def __init__(self, message: str, error_code: str = "E9000_INTERNAL_ERROR"):
        super().__init__(message)
        self.message = message
        self.error_code = error_code


class PepdTemporaryError(PepdError):
    """
    復旧可能なエラーを表す例外クラス。
    
    DBやファイルへの一時的な書き込み不能、一時的なネットワーク切断など、
    リトライや一定時間の待機によって解決する可能性があるエラーの場合に送出します。
    """
    def __init__(self, message: str, error_code: str = "E9000_INTERNAL_ERROR"):
        super().__init__(message, error_code)


class PepdFatalError(PepdError):
    """
    復旧不可能なエラーを表す例外クラス。
    
    設定ファイルが読み込めない、必須のディレクトリが存在しないなど、
    アプリケーションの続行が不可能なエラーの場合に送出します。
    """
    def __init__(self, message: str, error_code: str = "E9000_INTERNAL_ERROR"):
        super().__init__(message, error_code)

class DeviceInitialConfigurationError(PepdError):
    """
    機器の初期構成時、または接続・切断時にエラーが発生したときに利用する例外クラス。
    
    Adapterモジュールの init(), connect(), disconnect() 実行時において、
    対象の制御基盤に対して処理が継続できない場合に送出します。
    """
    def __init__(self, message: str, error_code: str = "E2001_PLATFORM_ADAPTER_FAILURE"):
        super().__init__(message, error_code)


class DeviceConfigurationError(PepdError):
    """
    機器の構成（設定適用）時にエラーが発生したときに利用する例外クラス。
    
    Adapterモジュールの set_config() 実行時において、
    対象の制御基盤から拒否された場合に送出します。
    """
    def __init__(self, message: str, error_code: str = "E2001_PLATFORM_ADAPTER_FAILURE"):
        super().__init__(message, error_code)
