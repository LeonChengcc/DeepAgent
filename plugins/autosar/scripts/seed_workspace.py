"""seed_workspace: copy real ARXML inputs plus the requirement spec into a workspace."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import ToolFailure, emit, run, write_json

PLUGIN = Path(__file__).resolve().parent.parent
DATA = PLUGIN / "data" / "real"

SCENARIOS = {
    "s1": {
        "source": "autosar-configurator/Example__instance__VCUEcuConfiguration.arxml",
        "module": "*",
        "requirements": [
            {
                "id": "REQ-001",
                "text": "EcuC 模块配置必须存在",
                "expect": {"kind": "ECUC-MODULE-CONFIGURATION-VALUES", "names": ["EcuC"]},
            },
            {
                "id": "REQ-002",
                "text": "至少存在一个容器配置",
                "expect": {"kind": "ECUC-CONTAINER-VALUE", "names": []},
            },
        ],
    },
    "s2": {
        "source": "autosar-configurator/Example__bswmd__ArcCore_EcucDefs_Com.arxml",
        "module": "Com",
        "requirements": [
            {
                "id": "REQ-101",
                "text": "Com 模块定义必须存在",
                "expect": {"kind": "ECUC-MODULE-DEF", "names": ["Com"]},
            },
            {
                "id": "REQ-102",
                "text": "Com 容器 ComConfig 必须存在",
                "expect": {"kind": "ECUC-CONTAINER-VALUE", "names": ["ComConfig"]},
            },
        ],
    },
    "s3": {
        "source": "cogu-as/examples__template__generated__ReceiverComponent.arxml",
        "module": "*",
        "requirements": [
            {
                "id": "REQ-201",
                "text": "接收组件 ReceiverComponent 必须存在",
                "expect": {"kind": "APPLICATION-SW-COMPONENT-TYPE", "names": ["ReceiverComponent"]},
            },
            {
                "id": "REQ-202",
                "text": "接收端口 EngineSpeed 必须存在",
                "expect": {"kind": "R-PORT-PROTOTYPE", "names": ["EngineSpeed"]},
            },
        ],
    },
    "s4": {
        "source": "cogu-as/examples__xml__component__data__SenderComponent.arxml",
        "module": "*",
        "requirements": [
            {
                "id": "REQ-301",
                "text": "发送组件 SenderComponent 必须存在",
                "expect": {"kind": "APPLICATION-SW-COMPONENT-TYPE", "names": ["SenderComponent"]},
            },
            {
                "id": "REQ-302",
                "text": "发送端口 EngineSpeed 必须存在",
                "expect": {"kind": "P-PORT-PROTOTYPE", "names": ["EngineSpeed"]},
            },
        ],
    },
    "s5": {
        "source": "autosar-configurator/Example__bswmd__ArcCore_EcucDefs_Dcm.arxml",
        "module": "Dcm",
        "requirements": [
            {
                "id": "REQ-401",
                "text": "Dcm 模块定义必须存在",
                "expect": {"kind": "ECUC-MODULE-DEF", "names": ["Dcm"]},
            },
            {
                "id": "REQ-402",
                "text": "Dcm 至少一个容器配置",
                "expect": {"kind": "ECUC-CONTAINER-VALUE", "names": []},
            },
        ],
    },
    "s6": {
        "source": "autosar-configurator/Example__bswmd__ArcCore_EcucDefs_Os.arxml",
        "module": "Os",
        "requirements": [
            {
                "id": "REQ-501",
                "text": "Os 模块定义必须存在",
                "expect": {"kind": "ECUC-MODULE-DEF", "names": ["Os"]},
            },
        ],
    },
    "s7": {
        "source": "autosar-configurator/Example__bswmd__ArcCore_EcucDefs_Os.arxml",
        "module": "Os",
        "requirements": [
            {
                "id": "REQ-601",
                "text": "故意引用不存在的元素以制造追溯缺口",
                "expect": {"kind": "ECUC-MODULE-DEF", "names": ["NotExistingModule"]},
            },
        ],
    },
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--output", default="spec/requirements.json")
    parser.add_argument("--input-dir", default="in")
    parser.add_argument("--baseline", default="baseline")
    args = parser.parse_args()

    scenario = SCENARIOS.get(args.scenario)
    if scenario is None:
        raise ToolFailure(f"unknown scenario '{args.scenario}'; have {sorted(SCENARIOS)}")
    source = DATA / scenario["source"]
    if not source.exists():
        raise ToolFailure(f"scenario source missing: {source}")

    input_dir = Path(args.input_dir)
    input_dir.mkdir(parents=True, exist_ok=True)
    target = input_dir / source.name.split("__")[-1]
    shutil.copy2(source, target)

    baseline_dir = Path(args.baseline)
    baseline_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, baseline_dir / target.name)

    spec = {
        "scenario": args.scenario,
        "source": str(source),
        "arxml": str(target),
        "module": scenario["module"],
        "requirements": scenario["requirements"],
        "hard_constraints": [
            "生成的头文件不得使用浮点类型",
            "所有需求必须被追溯覆盖且覆盖率 >= 0.9",
            "最终签收必须通过所有门禁",
        ],
    }
    write_json(args.output, spec)
    emit(
        {
            "ok": True,
            "scenario": args.scenario,
            "arxml": str(target),
            "spec": args.output,
            "requirements": len(spec["requirements"]),
        }
    )


if __name__ == "__main__":
    run(main)
