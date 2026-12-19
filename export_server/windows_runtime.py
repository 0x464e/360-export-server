import os
import sys
from pathlib import Path

from export_server.media import media_tools
from export_server.sdk_worker import has_models, helper_version


def configure_runtime() -> Path:
    root = Path(sys.executable).resolve().parent.parent
    sdk = root / "sdk"
    os.environ["EXPORT360_SDK_HELPER"] = str(sdk / "stitch-sdk-bridge.exe")
    os.environ["EXPORT360_SDK_MODELS"] = str(sdk / "models")
    os.environ["EXPORT360_MEDIA_BIN"] = str(root / "tools")
    return root


def runtime_diagnostics(root: Path) -> dict:
    sdk = root / "sdk"
    return {**media_tools(), "sdk": helper_version(sdk / "stitch-sdk-bridge.exe"),
            "models": has_models(sdk / "models")}
