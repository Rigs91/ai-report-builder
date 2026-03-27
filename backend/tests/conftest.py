from __future__ import annotations

from collections import defaultdict

import pytest

from app.services import repair
from app.services.repair_strategist import RepairStrategistResult, RepairStrategyTheme


class _DefaultRepairStrategistProvider:
    provider_name = "test"
    model_name = "test-model"

    def generate_strategy(self, request):
        recommended_action_ids: list[str] = []
        review_required_action_ids: list[str] = []
        grouped_actions: dict[str, list[str]] = defaultdict(list)

        for action in request.candidate_actions:
            grouped_actions[action.category].append(action.action_id)
            if action.requires_review:
                review_required_action_ids.append(action.action_id)
            else:
                recommended_action_ids.append(action.action_id)

        return RepairStrategistResult(
            strategy_status="ready",
            strategy_provider=self.provider_name,
            strategy_model=self.model_name,
            strategy_summary=["Test strategist accepted the deterministic repair candidates."],
            grouped_themes=[
                RepairStrategyTheme(
                    title=category.replace("_", " ").title(),
                    summary="Grouped for test coverage.",
                    action_ids=action_ids,
                )
                for category, action_ids in grouped_actions.items()
            ],
            recommended_action_ids=recommended_action_ids,
            review_required_action_ids=review_required_action_ids,
            blocked_action_ids=[],
            blocked_rationales=[],
            operator_summary=["Test strategist completed successfully."],
            notes=[],
        )


@pytest.fixture(autouse=True)
def stub_module2_strategist(monkeypatch):
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _DefaultRepairStrategistProvider())
    yield
