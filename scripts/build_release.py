"""Compatibility wrapper delegating to the root OS-targeted builder (`build.py`)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from build import (  # noqa: E402, F401
    build_native_pyinstaller,
    build_os_bundles,
    build_wheel_and_sdist,
    build_zipapp,
    clean_project,
    main,
    write_checksums,
)

if __name__ == "__main__":
    raise SystemExit(main())
