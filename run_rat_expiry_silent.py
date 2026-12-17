from pathlib import Path
import subprocess
from datetime import datetime

root = Path(__file__).resolve().parent
python = root / "venv" / "Scripts" / "python.exe"
manage = root / "manage.py"
log = root / "logs" / "rat_expiry.log"

log.parent.mkdir(exist_ok=True)

result = subprocess.run(
    [str(python), str(manage), "expire_rat_attempts"],
    cwd=root,
    capture_output=True,
    text=True
)

with log.open("a", encoding="utf-8") as f:
    f.write(f"\n[{datetime.now().isoformat()}]\n")
    f.write(result.stdout or "")
    f.write(result.stderr or "")
    f.write(f"Exit code: {result.returncode}\n")
