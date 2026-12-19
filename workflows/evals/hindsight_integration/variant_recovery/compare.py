"""Reload a complete original and a linked variant without moving any captures."""

import argparse
import json
from pathlib import Path

from workflows.evals.hindsight_integration.assessment_arms import (
    FinalOriginalReadback,
    ORIGINAL_PERSONA,
    VARIANT_PERSONA,
    require_persona_readback,
)
from workflows.evals.hindsight_integration.records import (
    model_from_json,
    read_json,
    seal,
)
from workflows.evals.hindsight_integration.wire_capture import require

from .evidence import controller_identity, load_history


def paired(history, final_original):
    require(
        not history.missing
        and len(history.selected) == 10
        and len(history.members) > 1,
        "incomplete_recovery",
    )
    final = model_from_json(FinalOriginalReadback, read_json(final_original))
    base = history.base
    require(
        final.activation_id == base.run.assessment_arm.source["activation_id"]
        and final.checked_at.timestamp() >= history.finished,
        "missing_post_recovery_original_readback",
    )
    require_persona_readback(final.persona, ORIGINAL_PERSONA, base.run.runtime)
    pairs = []
    prompts = {c.case_id: c.prompt for c in base.run.cases}
    for a in base.rows:
        b = history.selected[a["attempt"]]
        require(
            all(a[k] == b[k] for k in ("attempt", "case_id", "repeat")), "changed_pair"
        )
        pairs.append(
            {"prompt": prompts[a["case_id"]], "repeat": a["repeat"], "A": a, "B": b}
        )
    return seal(
        "linked-variant-comparison",
        {
            "character_review": "UNREVIEWED",
            "pairs": pairs,
            "reveal": {
                "A": {
                    "persona_key": ORIGINAL_PERSONA,
                    "report_sha256": base.report_sha256,
                },
                "B": {"persona_key": VARIANT_PERSONA, "members": history.members},
                "style_addition": history.manager.style_addition,
                "manager_binding_sha256": history.manager_sha,
                "original_input_review": [
                    v.model_dump(mode="json") for v in history.manager.inputs
                ],
            },
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, required=True)
    parser.add_argument("--variant", action="append", type=Path, required=True)
    parser.add_argument("--controller-revision", required=True)
    parser.add_argument("--final-original", type=Path, required=True)
    args = parser.parse_args()
    roots = [path.absolute() for path in args.variant]
    history = load_history(
        args.original.absolute(), roots, controller_identity(args.controller_revision)
    )
    print(
        json.dumps(paired(history, args.final_original), ensure_ascii=False, indent=2)
    )


if __name__ == "__main__":
    main()
