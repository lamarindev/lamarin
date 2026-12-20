"""Weights that move with your outcomes.

Every score records the features it used. A skip pushes those features down, an
interview or an offer pushes them up. The change is small and bounded, so one odd
week cannot flip the ranking, and the stored reasons still explain any score.
"""

from __future__ import annotations

LEARNING_RATE = {"skipped": -0.04, "rejected": -0.03, "interview": 0.05, "offer": 0.06}
DEFAULT = 1.0
FLOOR = 0.45
CEILING = 1.8
FEATURES = ("title", "skills", "location", "level", "salary", "remote", "english", "semantic")


def clamp(value: float) -> float:
    return max(FLOOR, min(CEILING, value))


def current(store) -> dict[str, float]:
    saved = store.get_weights()
    return {name: clamp(saved.get(name, DEFAULT)) for name in FEATURES}


def update(store) -> dict[str, float]:
    """Recompute weights from all feedback rows. Returns the new weights."""
    weights = {name: DEFAULT for name in FEATURES}
    for row in store.feedback_rows():
        signal = row["signal"]
        delta = LEARNING_RATE.get(signal)
        if delta is None:
            continue
        try:
            features = __import__("json").loads(row["features"] or "{}")
        except (ValueError, TypeError):
            continue
        for name in FEATURES:
            value = float(features.get(name, 0.0) or 0.0)
            if value > 0:
                weights[name] = clamp(weights[name] + delta * min(value, 1.0))
    store.set_weights(weights)
    return weights


def explain(weights: dict[str, float]) -> list[str]:
    lines = []
    for name in FEATURES:
        value = weights.get(name, DEFAULT)
        if abs(value - DEFAULT) < 0.005:
            continue
        direction = "up" if value > DEFAULT else "down"
        lines.append(f"{name}: {value:.2f} ({direction})")
    return lines
