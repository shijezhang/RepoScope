"""Browse an existing acceptance case without model requests or job mutations."""

import argparse
import json
from pathlib import Path

import uvicorn
from fastapi.responses import JSONResponse

from reposcope.api.app import create_app
from reposcope.config import Settings

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest", type=Path, default=ROOT / "benchmarks/results/agent-delivery-demo-2026-10-07.json"
    )
    parser.add_argument("--case", default="click-01")
    parser.add_argument("--port", type=int, default=18497)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Use a port from 1024 to 65535")
    if not args.manifest.is_file():
        parser.error("Acceptance manifest is unavailable; follow docs/agent-delivery-2026-10-07.md")
    cases = json.loads(args.manifest.read_text())["cases"]
    if args.list:
        for case in cases:
            print(f"{case['case_id']}: {case['description']}")
        return
    case = next((case for case in cases if case["case_id"] == args.case), None)
    if case is None:
        parser.error("Unknown case; use --list")
    home = (ROOT / case["home"]).resolve()
    if not home.is_relative_to(ROOT / "artifacts") or not (home / "reposcope.sqlite3").is_file():
        parser.error("Local evidence is missing; artifacts are deliberately not distributed with Git")
    app = create_app(Settings(home=home))
    job = app.state.store.job(case["run_id"])
    if not job["report"]:
        parser.error("Case has no saved report")

    @app.middleware("http")
    async def read_only_demo(request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            return JSONResponse(status_code=403, content={"code": "demo_read_only", "message": "历史证据演示为只读"})
        return await call_next(request)

    print(f"{case['description']}\n只读演示：http://127.0.0.1:{args.port}/?run={case['run_id']}", flush=True)
    print("仅浏览本地证据，不启动 worker、模型请求或 Docker 测试；Ctrl+C 停止。", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
