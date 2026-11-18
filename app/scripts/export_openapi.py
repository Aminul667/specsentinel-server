"""Write the OpenAPI description to a file for the frontend's type generator.

uv run poe openapi                  # → openapi.json
uv run python -m app.scripts.export_openapi path/to/file.json
"""

import json
import sys
from pathlib import Path

from app.main import app


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("openapi.json")
    target.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8")
    print(f"OpenAPI written to {target}")


if __name__ == "__main__":
    main()
