"""Launch the macOS desktop workbench from an IDE or the command file."""

from pathlib import Path
import subprocess
import sys


def main() -> int:
    if sys.platform != "darwin" or sys.version_info[:2] != (3, 12):
        print("WorkAgent 桌面版需要 macOS 和 Python 3.12。", file=sys.stderr)
        return 1
    project = Path(__file__).resolve().parent
    app = project / "dist" / "WorkAgent.app"
    if not app.is_dir():
        build = subprocess.run([str(project / "desktop" / "build.sh")], cwd=project)
        if build.returncode:
            return build.returncode
    return subprocess.run(["/usr/bin/open", str(app)]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
