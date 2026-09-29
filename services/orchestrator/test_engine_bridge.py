import json
from pathlib import Path

import pytest

from services.orchestrator.engine_bridge import PROJECT_ROOT, evaluate_fixture


CASE_DIRECTORY = PROJECT_ROOT / "fixtures" / "engine-cases"
CASES = sorted(CASE_DIRECTORY.glob("*.json"))


@pytest.mark.parametrize("path", CASES, ids=lambda path: path.stem)
def test_existing_engine_matches_mock_policy_decisions(path: Path) -> None:
    fixture = json.loads(path.read_text(encoding="utf-8"))
    result = evaluate_fixture(fixture)
    assert result["engineDecision"] == fixture["expected"]["engineDecision"]
    assert [(phase["policyId"], phase["decision"]) for phase in result["phases"]] == [
        (phase["policyId"], phase["decision"]) for phase in fixture["expected"]["phases"]
    ]
    if fixture["scenarioId"] == "missing":
        assert result["engineEvaluatedRoot"] is False
        assert all(phase["evaluatedByEngine"] is False for phase in result["phases"])


def _case() -> dict:
    return json.loads((CASE_DIRECTORY / "panel-support.json").read_text(encoding="utf-8"))


def test_duplicate_vote_is_rejected() -> None:
    fixture = _case()
    fixture["outputs"].append(fixture["outputs"][0])
    with pytest.raises(ValueError, match="Duplicate agent output"):
        evaluate_fixture(fixture)


def test_unknown_participant_is_rejected() -> None:
    fixture = _case()
    fixture["outputs"][0]["participantId"] = "unlisted_agent"
    with pytest.raises(ValueError, match="Unknown policy/participant"):
        evaluate_fixture(fixture)


def test_nonvote_cannot_smuggle_a_vote() -> None:
    fixture = _case()
    fixture["outputs"][0]["kind"] = "invalid"
    with pytest.raises(ValueError, match="Non-vote output contains a vote"):
        evaluate_fixture(fixture)


def test_dsl_workflow_mismatch_is_rejected() -> None:
    fixture = _case()
    fixture["workflow"]["layers"][0]["agentIds"][0] = "someone_else"
    with pytest.raises(ValueError, match="disagree"):
        evaluate_fixture(fixture)


def test_dsl_syntax_error_is_rejected() -> None:
    fixture = _case()
    fixture["dsl"] = fixture["dsl"].replace("MajorityPolicy", "NotAPolicy", 1)
    with pytest.raises(ValueError, match="Invalid Governance DSL"):
        evaluate_fixture(fixture)


def test_partial_valid_ballots_do_not_become_rejection() -> None:
    fixture = _case()
    fixture["outputs"][0]["kind"] = "abstain"
    fixture["outputs"][0].pop("vote")
    result = evaluate_fixture(fixture)
    assert result["engineDecision"] == "undecided"
    assert result["phases"][0]["evaluatedByEngine"] is False
    assert result["phases"][0]["closureReason"] == "scripted_deadline"


def test_incomplete_phase_cannot_accept_composed_root() -> None:
    fixture = json.loads((CASE_DIRECTORY / "consensus-support.json").read_text(encoding="utf-8"))
    second_policy = fixture["workflow"]["layers"][1]["policyId"]
    output = next(output for output in fixture["outputs"] if output["policyId"] == second_policy)
    output["kind"] = "abstain"
    output.pop("vote")
    result = evaluate_fixture(fixture)
    assert result["phases"][0]["decision"] == "accepted"
    assert result["phases"][1]["decision"] == "undecided"
    assert result["engineDecision"] == "undecided"
    assert result["engineEvaluatedRoot"] is False


def test_tampered_threshold_is_rejected() -> None:
    fixture = _case()
    fixture["dsl"] = fixture["dsl"].replace("ratio: 0.5", "ratio: 0.8")
    with pytest.raises(ValueError, match="Unexpected voting ratio"):
        evaluate_fixture(fixture)
