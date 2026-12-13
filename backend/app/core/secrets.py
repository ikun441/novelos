"""Store local model credentials outside database backups and Git."""
import json
import os
import re
import tempfile
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
LOCAL_ENV_FILE = PROJECT_ROOT / ".env.local"
SECRET_NAME = "OPENAI_API_KEY"


class LocalSecretStore:
    def get(self) -> str:
        environment_secret = os.environ.get(SECRET_NAME, "").strip()
        if environment_secret:
            return environment_secret
        if not LOCAL_ENV_FILE.is_file():
            return ""
        if LOCAL_ENV_FILE.stat().st_mode & 0o077:
            raise PermissionError("本地密钥配置文件权限过于宽松，请限制为当前用户可读写。")
        for line in LOCAL_ENV_FILE.read_text(encoding="utf-8").splitlines():
            if not re.match(rf"^\s*{SECRET_NAME}\s*=", line):
                continue
            value = line.split("=", 1)[1].strip()
            try:
                decoded = json.loads(value)
            except json.JSONDecodeError:
                decoded = value
            return decoded if isinstance(decoded, str) else ""
        return ""

    def set(self, secret: str) -> None:
        secret = secret.strip()
        if not secret or "\n" in secret or "\r" in secret:
            raise ValueError("API Key 格式无效。")

        LOCAL_ENV_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lines = LOCAL_ENV_FILE.read_text(encoding="utf-8").splitlines() if LOCAL_ENV_FILE.exists() else []
        assignment = f"{SECRET_NAME}={json.dumps(secret)}"
        replaced = False
        updated_lines = []
        for line in lines:
            if re.match(rf"^\s*{SECRET_NAME}\s*=", line):
                if not replaced:
                    updated_lines.append(assignment)
                    replaced = True
            else:
                updated_lines.append(line)
        if not replaced:
            updated_lines.append(assignment)

        descriptor, temporary_path = tempfile.mkstemp(
            prefix=".env.local.", dir=LOCAL_ENV_FILE.parent, text=True
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                os.fchmod(output.fileno(), 0o600)
                output.write("\n".join(updated_lines) + "\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary_path, LOCAL_ENV_FILE)
            os.chmod(LOCAL_ENV_FILE, 0o600)
        except BaseException:
            Path(temporary_path).unlink(missing_ok=True)
            raise
        os.environ[SECRET_NAME] = secret
