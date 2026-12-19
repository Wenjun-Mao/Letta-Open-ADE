"""Frozen Mandarin cases and evaluator-only calibration material."""

from __future__ import annotations

import hashlib
from pathlib import Path

from pydantic import Field

from .models import Case, Family, Identifier, Judgment, LENSES, Record, Text
from .records import digest, model_from_json, read_json

WORKFLOW_ROOT = Path(__file__).resolve().parent
FIXTURES = WORKFLOW_ROOT / "fixtures"
PROJECT_ROOT = WORKFLOW_ROOT.parents[2]
MANDARIN_CHOICE_SUITE = "mandarin-choice-v1"
MANDARIN_CHOICE_IDS = ("q01-relevant", "q01-two-options", "q01-unrelated")
LIVE_CHOICE_SUITE = "mandarin-choice-live-v1"
LIVE_CHOICE_IDS = (*MANDARIN_CHOICE_IDS, "q01-breakfast-pick", "q01-breakfast-pair")
LIVE_CHOICE_REPEATS = 2
LIVE_CHOICE_SHA256 = "fd9b6aadb67e704e27a0f561899dd81ed5ce22bf5784b8c1376188a9844daf4f"
ORIGINAL_PERSONA = "chat_linxiaotang"
VARIANT_PERSONA = "chat_linxiaotang_restraint_v1"


class Calibration(Record):
    example_id: Identifier
    case_id: Identifier
    reply: Text
    judgments: dict[str, Judgment]


class CaseFile(Record):
    family: Family
    cases: list[Case] = Field(min_length=1)


class Catalog(Record):
    schema_version: int
    suite_revision: Text
    case_files: list[Text] = Field(min_length=1)
    persona_file: Text
    calibration_file: Text


def _local_file(root: Path, name: str) -> Path:
    path = root / name
    if Path(name).name != name or path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular fixture in {root}: {name}")
    return path


def build_lock(root: Path = FIXTURES) -> dict:
    catalog = model_from_json(Catalog, read_json(root / "catalog.json"))
    names = [
        "catalog.json",
        *catalog.case_files,
        catalog.persona_file,
        catalog.calibration_file,
    ]
    if len(set(names)) != len(names):
        raise ValueError("Duplicate fixture file")
    files = {
        name: hashlib.sha256(_local_file(root, name).read_bytes()).hexdigest()
        for name in sorted(names)
    }
    payload = {
        "schema_version": 1,
        "suite_revision": catalog.suite_revision,
        "files": files,
    }
    return {**payload, "sha256": digest(payload)}


def load_suite(root: Path = FIXTURES) -> dict:
    lock = read_json(root / "lock.json")
    if lock != build_lock(root):
        raise ValueError(
            "Frozen fixture bytes changed; review a new suite revision and lock"
        )
    catalog = model_from_json(Catalog, read_json(root / "catalog.json"))
    if catalog.schema_version != 1:
        raise ValueError("Unsupported case catalog version")
    cases: dict[str, Case] = {}
    for name in catalog.case_files:
        group = model_from_json(CaseFile, read_json(_local_file(root, name)))
        for case in group.cases:
            if case.family != group.family or case.case_id in cases:
                raise ValueError("Mismatched family or duplicate case ID")
            cases[case.case_id] = case
    if {case.family for case in cases.values()} != {"Q01", "Q02", "Q03", "Q04", "Q05"}:
        raise ValueError("The starter suite must cover all five promises")
    persona = read_json(_local_file(root, catalog.persona_file))
    if set(persona) != {"key", "source", "content", "content_sha256"}:
        raise ValueError("Malformed persona snapshot")
    if not isinstance(persona["content"], str) or not persona["content"].strip():
        raise ValueError("Empty persona snapshot")
    if (
        hashlib.sha256(persona["content"].encode()).hexdigest()
        != persona["content_sha256"]
    ):
        raise ValueError("Persona content/hash mismatch")
    examples = _load_calibration(
        read_json(_local_file(root, catalog.calibration_file)), cases
    )
    if {cases[item.case_id].family for item in examples.values()} != {
        case.family for case in cases.values()
    }:
        raise ValueError("Calibration examples must cover all five promises")
    return {
        "revision": catalog.suite_revision,
        "sha256": lock["sha256"],
        "cases": cases,
        "persona": persona,
        "calibration": examples,
    }


def _load_calibration(
    raw_examples: dict, cases: dict[str, Case]
) -> dict[str, Calibration]:
    if (
        set(raw_examples) != {"status", "examples"}
        or raw_examples["status"] != "authored_not_observed"
    ):
        raise ValueError("Calibration must be explicitly authored, not model evidence")
    examples = {}
    for raw in raw_examples["examples"]:
        example = model_from_json(Calibration, raw)
        if example.case_id not in cases or example.example_id in examples:
            raise ValueError("Unknown calibration case or duplicate example ID")
        if set(example.judgments) != set(LENSES):
            raise ValueError("Calibration requires all three lenses")
        if any(
            not item.quote or item.quote not in example.reply
            for item in example.judgments.values()
        ):
            raise ValueError("Calibration quote must occur in its authored reply")
        examples[example.example_id] = example
    return examples


def load_mandarin_choice_suite(root: Path = FIXTURES) -> dict:
    starter = load_suite(root)
    fixture = _local_file(root, f"{MANDARIN_CHOICE_SUITE}.json")
    lock = read_json(_local_file(root, f"{MANDARIN_CHOICE_SUITE}.lock.json"))
    payload = {
        "schema_version": 1,
        "suite_revision": MANDARIN_CHOICE_SUITE,
        "starter_sha256": starter["sha256"],
        "fixture_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
        "case_ids": list(MANDARIN_CHOICE_IDS),
    }
    if lock != {**payload, "sha256": digest(payload)}:
        raise ValueError(
            "Frozen Mandarin choice suite changed; review a new revision and lock"
        )

    raw = read_json(fixture)
    if set(raw) != {"case", "calibration"}:
        raise ValueError("Expected one new Mandarin choice case and its calibration")
    new_case = model_from_json(Case, raw["case"])
    relevant, options, unrelated = MANDARIN_CHOICE_IDS
    if (
        new_case.case_id != options
        or options in starter["cases"]
        or {relevant, unrelated} - starter["cases"].keys()
    ):
        raise ValueError("Mandarin choice suite requires its exact three case IDs")
    cases = {
        relevant: starter["cases"][relevant],
        options: new_case,
        unrelated: starter["cases"][unrelated],
    }
    suite_history = []
    suite_prompts = []
    for case in cases.values():
        actor = actor_material(case)
        suite_prompts.append(actor.pop("prompt"))
        suite_history.append(actor)
    if (
        not (suite_history[0] == suite_history[1] == suite_history[2])
        or len(set(suite_prompts)) != 3
    ):
        raise ValueError(
            "Mandarin choice actor inputs must vary only in the current prompt"
        )

    extra = _load_calibration(raw["calibration"], cases)
    relevant_examples = {
        name: starter["calibration"][name]
        for name in ("q01-useful", "q01-repeat-question")
        if name in starter["calibration"]
    }
    if (
        [item.case_id for item in relevant_examples.values()] != [relevant, relevant]
        or [item.case_id for item in extra.values()]
        != [options, options, unrelated, unrelated]
        or relevant_examples.keys() & extra.keys()
    ):
        raise ValueError(
            "Mandarin choice suite requires two authored examples per case"
        )
    return {
        "revision": MANDARIN_CHOICE_SUITE,
        "sha256": lock["sha256"],
        "cases": cases,
        "persona": starter["persona"],
        "calibration": {**relevant_examples, **extra},
    }


def load_live_choice_suite(root: Path = FIXTURES) -> dict:
    choice = load_mandarin_choice_suite(root)
    raw = read_json(_local_file(root, f"{LIVE_CHOICE_SUITE}.json"))
    if set(raw) != {"breakfast_seed", "breakfast_pick", "breakfast_pair", "rubrics"}:
        raise ValueError("Unexpected live-choice fixture fields")
    rubrics = raw["rubrics"]
    if set(rubrics) != {"decision", "options", "unrelated"}:
        raise ValueError("Unexpected live-choice rubrics")
    tea = [case.model_dump(mode="json") for case in choice["cases"].values()]
    cases = [
        {**case, "revision": case["revision"] + 1, "rubric": rubrics[lens]}
        for case, lens in zip(tea, ("decision", "options", "unrelated"), strict=True)
    ]
    for index, request, title, lens in (
        (0, "breakfast_pick", "Decide on the usual breakfast", "decision"),
        (1, "breakfast_pair", "Let the user choose their breakfast", "options"),
    ):
        base = tea[index]
        cases.append(
            {
                **base,
                "case_id": LIVE_CHOICE_IDS[len(cases)],
                "title": title,
                "history": [{**base["history"][0], "content": raw["breakfast_seed"]}],
                "prompt": raw[request],
                "rubric": rubrics[lens],
            }
        )
    payload = {
        "schema_version": 1,
        "suite_revision": LIVE_CHOICE_SUITE,
        "starter_sha256": read_json(root / "lock.json")["sha256"],
        "choice_sha256": choice["sha256"],
        "repeats": LIVE_CHOICE_REPEATS,
        "cases": cases,
    }
    if (
        digest(payload) != LIVE_CHOICE_SHA256
        or choice["persona"]["key"] != ORIGINAL_PERSONA
    ):
        raise ValueError("Frozen live Mandarin choice selection changed")
    return {
        "revision": LIVE_CHOICE_SUITE,
        "sha256": LIVE_CHOICE_SHA256,
        "cases": {case["case_id"]: model_from_json(Case, case) for case in cases},
        "persona": choice["persona"],
    }


def actor_material(case: Case) -> dict:
    """Only scripted dialogue and scope; expected meanings never enter model input."""
    return {
        "language": case.language,
        "source_scope": case.source_scope.model_dump(),
        "target_scope": case.target_scope.model_dump(),
        "history_kind": case.history_kind,
        "history": [message.model_dump() for message in case.history],
        "prompt": case.prompt,
    }
