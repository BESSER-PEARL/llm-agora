"""Short-unit deadline probes without changing or misrepresenting DSL text."""

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from services.orchestrator.engine_bridge import _load_engine, _parse_policy
from services.orchestrator.policy_compiler import compile_config


@pytest.mark.parametrize("seconds", [1, 600])
def test_engine_schedules_short_deadlines_from_in_memory_offset(seconds: int) -> None:
    """Exercise the original scheduler and matcher; no real clock wait is needed."""
    config = {
        "schemaVersion": "0.1.0",
        "templateId": "panel",
        "layers": [{"id": "layer_1", "agentCount": 2,
                    "procedure": "MajorityPolicy", "deadlineDays": 1}],
    }
    dsl, _ = compile_config(config)
    assert "Deadline: 1 days" in dsl
    policy = _parse_policy(dsl)
    deadline = next(cond for cond in policy.conditions if type(cond).__name__ == "Deadline")
    assert deadline.offset == timedelta(days=1)

    # Test-only workaround until the grammar accepts seconds and minutes.
    deadline.offset = timedelta(seconds=seconds)
    _, _, _, _, Interaction = _load_engine()
    from governance.engine.events import DeadlineEvent
    from governance.engine.semantics.helpers import start_policies

    class Collector:
        def __init__(self) -> None:
            self.events = []

        def receive_event(self, event) -> None:
            self.events.append(event)

    interaction = Interaction()
    interaction.register_individuals(set(policy.participants))
    creator = interaction.get_or_create_dynamic_individual("deadline_probe_creator")
    collaboration = interaction.propose(creator, 1, policy.scope, "Synthetic deadline probe", None)
    collector = Collector()
    before = datetime.now().timestamp()
    start_policies(collector, [policy], collaboration)
    event = next(event for event in collector.events if isinstance(event, DeadlineEvent))
    assert event.policy is policy
    assert seconds <= event._timestamp - before < seconds + 2

    with patch("governance.engine.events.datetime") as clock:
        clock.now.return_value.timestamp.return_value = event._timestamp
        assert event.is_matching(event) is False
        clock.now.return_value.timestamp.return_value = event._timestamp + 0.001
        assert event.is_matching(event) is True
