"""Unit tests for feedback learning engine and scoring weight adaptation.

Governed by V3_PLAN.md Phase 8, Task 8.5.
"""

from pathlib import Path

import pytest

from autoclipper.feedback import FeedbackStore, FeedbackWeightLearner
from autoclipper.models import Candidate


def test_feedback_store_record_and_persist(tmp_path: Path):
    """Verify storing accept/reject/trim decisions persists to JSON and reloads."""
    store_file = tmp_path / "feedback.json"
    store = FeedbackStore(store_path=store_file)

    store.record_decision(
        decision="accept",
        features={"llm": 0.8, "energy": 0.9, "laughter": 0.7},
        clip_id="clip_101",
    )
    store.record_decision(
        decision="reject",
        features={"llm": 0.5, "energy": 0.1, "laughter": 0.0},
        clip_id="clip_102",
    )
    store.record_decision(
        decision="trim",
        features={"llm": 0.7, "energy": 0.6, "laughter": 0.4},
        clip_id="clip_103",
        trim_delta_s=-2.5,
    )

    assert store.count() == 3

    # Reload from disk
    store_reloaded = FeedbackStore(store_path=store_file)
    records = store_reloaded.get_records()
    assert len(records) == 3
    assert records[0].clip_id == "clip_101"
    assert records[0].label == 1.0
    assert records[1].label == 0.0
    assert records[2].label == 0.7
    assert records[2].trim_delta_s == -2.5


def test_feedback_store_invalid_decision_raises(tmp_path: Path):
    """Verify invalid decision strings raise ValueError."""
    store = FeedbackStore(store_path=tmp_path / "feedback.json")
    with pytest.raises(ValueError):
        store.record_decision(decision="maybe", features={})


def test_feedback_store_reset(tmp_path: Path):
    """Verify wipe/reset removes all records and deletes storage file."""
    store_file = tmp_path / "feedback.json"
    store = FeedbackStore(store_path=store_file)
    store.record_decision(decision="accept", features={"llm": 0.9})
    assert store.count() == 1
    assert store_file.exists()

    store.reset()
    assert store.count() == 0
    assert not store_file.exists()


def test_feedback_store_export(tmp_path: Path):
    """Verify exporting feedback decisions produces a valid JSON export file."""
    store = FeedbackStore(store_path=tmp_path / "store.json")
    store.record_decision(decision="accept", features={"llm": 0.9}, clip_id="clip_exp")

    exp_file = tmp_path / "exports" / "feedback_export.json"
    out_path = store.export(exp_file)
    assert out_path.exists()
    content = out_path.read_text(encoding="utf-8")
    assert "clip_exp" in content


def test_learner_few_samples_returns_base_weights(tmp_path: Path):
    """Verify learner returns unchanged default weights when samples < min_samples."""
    store = FeedbackStore(store_path=tmp_path / "store.json")
    store.record_decision(decision="accept", features={"llm": 0.9})
    store.record_decision(decision="reject", features={"llm": 0.1})

    learner = FeedbackWeightLearner(store=store)
    weights = learner.train_weights(min_samples=4)
    # Weights should match base default weights
    assert weights == learner.base_weights


def test_learner_weight_adaptation_on_energy_preference(tmp_path: Path):
    """Verify learner measurably increases energy weight when user repeatedly accepts high energy clips."""
    store = FeedbackStore(store_path=tmp_path / "store.json")

    # User accepts high-energy clips, rejects low-energy clips
    for i in range(5):
        store.record_decision(
            decision="accept",
            features={"llm": 0.5, "energy": 0.95, "laughter": 0.8},
            clip_id=f"acc_{i}",
        )
        store.record_decision(
            decision="reject",
            features={"llm": 0.5, "energy": 0.05, "laughter": 0.0},
            clip_id=f"rej_{i}",
        )

    learner = FeedbackWeightLearner(store=store)
    adjusted_weights = learner.train_weights(min_samples=4)

    # Energy weight should have increased above base weight (0.15)
    assert adjusted_weights["energy"] > learner.base_weights["energy"]


def test_ranking_shift_toward_accepted_clips_on_held_out_set(tmp_path: Path):
    """Verify acceptance criteria: ranking measurably shifts toward accepted clips on held-out set."""
    store = FeedbackStore(store_path=tmp_path / "store.json")

    # Preference signal: User loves laughter and energy
    for i in range(6):
        store.record_decision(
            decision="accept",
            features={"llm": 0.4, "energy": 0.9, "laughter": 0.9},
            clip_id=f"pos_{i}",
        )
        store.record_decision(
            decision="reject",
            features={"llm": 0.8, "energy": 0.1, "laughter": 0.0},
            clip_id=f"neg_{i}",
        )

    learner = FeedbackWeightLearner(store=store)

    # Held out set:
    # cand_a: High LLM (0.95), low energy (0.1), no laughter (0.0) -> ranked #1 initially
    # cand_b: Lower LLM (0.40), medium-high energy (0.7), laughter (0.6) -> ranked #2 initially
    cand_a = Candidate(
        start=0.0,
        end=30.0,
        text="Candidate A",
        reason="high llm",
        llm=0.95,
        energy=0.1,
        laughter=0.0,
    )
    cand_b = Candidate(
        start=30.0,
        end=60.0,
        text="Candidate B",
        reason="high energy and comedy",
        llm=0.40,
        energy=0.7,
        laughter=0.6,
    )

    held_out = [cand_a, cand_b]

    # Evaluate shift targeting "Candidate B" (the accepted type)
    eval_res = learner.evaluate_shift(held_out, accepted_ids=["Candidate B"])

    assert eval_res["shift_detected"] is True
    # Initial rank of Candidate B under base weights was 2; after learning it shifts to 1
    assert eval_res["mean_rank_base"] == 2.0
    assert eval_res["mean_rank_learned"] == 1.0
    assert eval_res["rank_improvement"] > 0
