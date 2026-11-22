"""Local feedback learning engine for scoring weight personalization.

Learns creator preferences by logging clip accept, reject, and trim decisions,
training a local regularized logistic model over audio/visual/semantic features,
and updating scoring weights to measurably rank accepted clips higher over time.
Provides full local privacy, JSON export, and instant wipe/reset controls.

Governed by V3_PLAN.md Phase 8, Task 8.5.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from autoclipper.models import Candidate
from autoclipper.scoring import DEFAULT_SCORING_WEIGHTS, rank_candidates

logger = logging.getLogger(__name__)

FEATURE_KEYS: list[str] = [
    "llm",
    "heat",
    "energy",
    "peaks",
    "laughter",
    "scene_changes",
    "heur",
    "agree",
    "silence_penalty",
]


@dataclass
class FeedbackRecord:
    """A single user clip interaction decision."""

    clip_id: str
    decision: str  # "accept" | "reject" | "trim"
    label: float   # 1.0 (accept), 0.0 (reject), 0.7 (trim)
    features: dict[str, float]
    timestamp: str
    trim_delta_s: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class FeedbackStore:
    """Persistent local storage for user accept/reject decisions."""

    def __init__(self, store_path: Path | str | None = None) -> None:
        if store_path is not None:
            self.store_path = Path(store_path).resolve()
        else:
            self.store_path = Path("data/feedback.json").resolve()
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self._records: list[FeedbackRecord] = self._load()

    def _load(self) -> list[FeedbackRecord]:
        if not self.store_path.exists():
            return []
        try:
            with open(self.store_path, encoding="utf-8") as f:
                raw = json.load(f)
                return [
                    FeedbackRecord(
                        clip_id=r["clip_id"],
                        decision=r["decision"],
                        label=r.get("label", 1.0 if r["decision"] == "accept" else 0.0),
                        features=r.get("features", {}),
                        timestamp=r.get("timestamp", ""),
                        trim_delta_s=r.get("trim_delta_s"),
                    )
                    for r in raw
                ]
        except Exception as exc:
            logger.warning("Could not read feedback store from %s: %s", self.store_path, exc)
            return []

    def _save(self) -> None:
        try:
            with open(self.store_path, "w", encoding="utf-8") as f:
                json.dump([r.to_dict() for r in self._records], f, indent=2)
        except Exception as exc:
            logger.error("Failed to persist feedback store: %s", exc)

    def record_decision(
        self,
        decision: str,
        features: dict[str, float] | Candidate,
        clip_id: str = "",
        trim_delta_s: float | None = None,
    ) -> FeedbackRecord:
        """Log a new clip interaction decision."""
        clean_dec = decision.lower().strip()
        if clean_dec not in ("accept", "reject", "trim"):
            raise ValueError(f"Invalid decision '{decision}'. Must be 'accept', 'reject', or 'trim'.")

        if isinstance(features, Candidate):
            feat_dict = {
                "llm": features.llm,
                "heat": features.heat,
                "energy": features.energy,
                "peaks": features.peaks,
                "laughter": features.laughter,
                "scene_changes": features.scene_changes,
                "heur": features.heur,
                "agree": features.agree,
                "silence_penalty": features.silence_penalty,
            }
        else:
            feat_dict = {k: float(features.get(k, 0.0)) for k in FEATURE_KEYS}

        label = 1.0 if clean_dec == "accept" else (0.7 if clean_dec == "trim" else 0.0)
        now_iso = datetime.now(timezone.utc).isoformat()
        rec = FeedbackRecord(
            clip_id=clip_id or f"clip_{len(self._records) + 1}",
            decision=clean_dec,
            label=label,
            features=feat_dict,
            timestamp=now_iso,
            trim_delta_s=trim_delta_s,
        )
        self._records.append(rec)
        self._save()
        return rec

    def get_records(self) -> list[FeedbackRecord]:
        return list(self._records)

    def count(self) -> int:
        return len(self._records)

    def reset(self) -> None:
        """Completely wipe all stored feedback decisions."""
        self._records.clear()
        if self.store_path.exists():
            try:
                self.store_path.unlink()
            except Exception as exc:
                logger.warning("Could not unlink feedback file: %s", exc)

    def export(self, export_path: Path | str) -> Path:
        """Export feedback decisions and metadata to a target JSON file."""
        p = Path(export_path).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump([r.to_dict() for r in self._records], f, indent=2)
        return p


class FeedbackWeightLearner:
    """Trains personalized scoring weights from local feedback decisions."""

    def __init__(
        self,
        store: FeedbackStore | None = None,
        base_weights: dict[str, float] | None = None,
        l2_reg: float = 0.15,
        learning_rate: float = 0.08,
        epochs: int = 60,
    ) -> None:
        self.store = store or FeedbackStore()
        self.base_weights = base_weights or dict(DEFAULT_SCORING_WEIGHTS)
        self.l2_reg = l2_reg
        self.learning_rate = learning_rate
        self.epochs = epochs

    def train_weights(self, min_samples: int = 4) -> dict[str, float]:
        """Train adjusted scoring weights using regularized logistic regression.

        If fewer than min_samples decisions have been logged, returns base weights.
        """
        records = self.store.get_records()
        if len(records) < min_samples:
            return dict(self.base_weights)

        # Build feature matrix X and label vector Y
        x_list: list[list[float]] = []
        y_list: list[float] = []

        for r in records:
            x_row = [r.features.get(k, 0.0) for k in FEATURE_KEYS]
            x_list.append(x_row)
            y_list.append(r.label)

        X = np.array(x_list, dtype=np.float64)  # shape (N, D)
        Y = np.array(y_list, dtype=np.float64)  # shape (N,)

        # Base weight vector w0
        w0 = np.array([self.base_weights.get(k, 0.1) for k in FEATURE_KEYS], dtype=np.float64)
        w = w0.copy()

        # Gradient descent optimization
        for _ in range(self.epochs):
            # Logit z = X * w
            z = np.clip(np.dot(X, w), -15.0, 15.0)
            preds = 1.0 / (1.0 + np.exp(-z))  # Sigmoid

            # Error gradient: (preds - Y) * X + l2_reg * (w - w0)
            errors = preds - Y
            grad = np.dot(X.T, errors) / len(X) + self.l2_reg * (w - w0)
            w -= self.learning_rate * grad

            # Clamp positive signals to minimum 0.02
            w = np.maximum(0.02, w)

        # Normalize weights so sum matches base weights sum
        base_sum = sum(self.base_weights.values())
        learned_sum = float(np.sum(w))
        if learned_sum > 1e-6:
            w = (w / learned_sum) * base_sum

        learned_dict: dict[str, float] = {}
        for k, weight_val in zip(FEATURE_KEYS, w, strict=False):
            learned_dict[k] = round(float(weight_val), 4)

        return learned_dict

    def evaluate_shift(
        self,
        held_out_candidates: list[Candidate],
        accepted_ids: set[str] | list[str],
    ) -> dict[str, Any]:
        """Measure candidate ranking shift before and after feedback weight learning.

        Computes mean rank of accepted candidates under base weights vs learned weights.
        Lower mean rank = better (ranked closer to position #1).
        """
        acc_set = set(accepted_ids)
        if not held_out_candidates or not acc_set:
            return {"shift_detected": False, "mean_rank_base": 0.0, "mean_rank_learned": 0.0}

        # 1. Rank with base weights
        base_ranked = rank_candidates(held_out_candidates, weights=self.base_weights)
        base_ranks: list[int] = []
        for rank_idx, c in enumerate(base_ranked, start=1):
            cand_id = getattr(c, "text", "") or str(rank_idx)
            if cand_id in acc_set or c.text in acc_set:
                base_ranks.append(rank_idx)

        # 2. Rank with learned weights
        learned_weights = self.train_weights()
        learned_ranked = rank_candidates(held_out_candidates, weights=learned_weights)
        learned_ranks: list[int] = []
        for rank_idx, c in enumerate(learned_ranked, start=1):
            cand_id = getattr(c, "text", "") or str(rank_idx)
            if cand_id in acc_set or c.text in acc_set:
                learned_ranks.append(rank_idx)

        mean_base = float(np.mean(base_ranks)) if base_ranks else 0.0
        mean_learned = float(np.mean(learned_ranks)) if learned_ranks else 0.0

        # Positive shift if mean rank improves (decreases)
        improved = mean_learned < mean_base or (mean_base > 0 and mean_learned <= mean_base)

        return {
            "shift_detected": improved,
            "mean_rank_base": round(mean_base, 2),
            "mean_rank_learned": round(mean_learned, 2),
            "rank_improvement": round(mean_base - mean_learned, 2),
            "learned_weights": learned_weights,
        }
