"""Run any workflow end to end with the real dev agent.

Used by the platform acceptance script; one process per workflow.

    python -m tools.acceptance flow_com_defs WO-201
"""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harness.app import build_app
from harness.render import Renderer


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: acceptance <workflow> [order]", file=sys.stderr)
        return 2
    workflow, order = argv[0], argv[1] if len(argv) > 1 else "WO-ACC"
    app = build_app(profile_id="autosar", work_order_id=order, run_id=f"acc-{workflow}")
    app.renderer = Renderer(app.config.render)

    app.store.publish(
        work_order_id=order,
        goal=f"按工作流 {workflow} 完成抽取、检查、追溯与签收",
        acceptance=["全部步骤产物齐备", "签收门禁通过", "追溯覆盖率 >= 0.9"],
        inputs={"arxml": "in/seed.arxml"},
        constraints=["头文件不得使用浮点类型"],
        source="acceptance",
        workflow=f"autosar:{workflow}",
    )
    app.run_dev()
    done = app.done_steps()
    total = app.workflow_step_ids()
    print(f"RESULT {workflow} done={len(done)}/{len(total)} steps={done}")
    app.bus.close()
    return 0 if len(done) == len(total) else 4


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
