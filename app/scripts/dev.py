"""Development server with auto-reload: `uv run poe dev` (optionally `--port 8001`).

Why not `uvicorn --reload`? On Windows, uvicorn's reloader restarts the server by sending
a Ctrl+C event, and Windows delivers that to EVERY process in the terminal, including
`uv` and `poe`. They treat it as the user pressing Ctrl+C and exit, so the dev server
stops on the first code change. Here `watchfiles` restarts only the server process
(on Windows it terminates that one process; elsewhere it sends it SIGINT).

Watches `app/` (*.py and email templates) and `.env`.
"""

import argparse
from pathlib import Path

import uvicorn
from watchfiles import DefaultFilter, run_process
from watchfiles.main import FileChange

_WATCHED_SUFFIXES = (".py", ".html")


class _DevFilter(DefaultFilter):
    def __call__(self, change: object, path: str) -> bool:
        name = Path(path).name
        watched = name == ".env" or name.endswith(_WATCHED_SUFFIXES)
        return watched and super().__call__(change, path)  # type: ignore[arg-type]


def _serve(host: str, port: int) -> None:
    uvicorn.run("app.main:app", host=host, port=port)


def _on_change(changes: set[FileChange]) -> None:
    paths = sorted({Path(path).name for _, path in changes})
    print(f"Detected changes in {', '.join(paths)}. Restarting...", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the API with auto-reload")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    watch_paths = [Path("app")]
    if Path(".env").exists():
        watch_paths.append(Path(".env"))

    run_process(
        *watch_paths,
        target=_serve,
        args=(args.host, args.port),
        watch_filter=_DevFilter(),
        callback=_on_change,
    )


if __name__ == "__main__":
    main()
