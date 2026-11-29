"""Expected Threat (xT), after Karun Singh (2018). Pure numpy.

The pitch is cut into a grid (16 x 12 by default). For each cell z:
- s(z): share of actions in z that are shots; m(z) = 1 - s(z) are moves (passes, carries)
- g(z): share of shots from z that are goals
- T(z -> z'): share of moves from z that *successfully* end in z' (failed moves lose
  the ball and carry no threat, so each row sums to <= 1)

xT(z) = s(z) g(z) + m(z) * sum_z' T(z -> z') xT(z'), solved by value iteration.
A successful move is then worth xT(end) - xT(start).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray

PITCH_LENGTH, PITCH_WIDTH = 120.0, 80.0


def cell_index(x: ArrayLike, y: ArrayLike, nx: int, ny: int) -> NDArray[np.int64]:
    """Flat cell index (row-major: row = y band, column = x band) for pitch coordinates."""
    col = np.clip((np.asarray(x, float) / PITCH_LENGTH * nx).astype(int), 0, nx - 1)
    row = np.clip((np.asarray(y, float) / PITCH_WIDTH * ny).astype(int), 0, ny - 1)
    return np.asarray(row * nx + col, dtype=np.int64)


@dataclass(frozen=True)
class XTGrid:
    nx: int
    ny: int
    values: NDArray[np.float64]  # shape (ny, nx); row 0 is y in [0, 80/ny)
    shot_prob: NDArray[np.float64]
    goal_prob: NDArray[np.float64]
    move_prob: NDArray[np.float64]
    iterations: int
    n_moves: int
    n_shots: int

    def value_at(self, x: ArrayLike, y: ArrayLike) -> NDArray[np.float64]:
        idx = cell_index(x, y, self.nx, self.ny)
        return np.asarray(self.values.ravel()[idx], dtype=np.float64)

    def to_dict(self) -> dict[str, object]:
        return {
            "nx": self.nx,
            "ny": self.ny,
            "values": self.values.round(6).tolist(),
            "shot_prob": self.shot_prob.round(6).tolist(),
            "goal_prob": self.goal_prob.round(6).tolist(),
            "move_prob": self.move_prob.round(6).tolist(),
            "iterations": self.iterations,
            "n_moves": self.n_moves,
            "n_shots": self.n_shots,
        }

    @classmethod
    def from_dict(cls, d: dict[str, object]) -> XTGrid:
        def arr(key: str) -> NDArray[np.float64]:
            return np.asarray(d[key], dtype=np.float64)

        return cls(
            int(d["nx"]),  # type: ignore[call-overload]
            int(d["ny"]),  # type: ignore[call-overload]
            arr("values"),
            arr("shot_prob"),
            arr("goal_prob"),
            arr("move_prob"),
            int(d["iterations"]),  # type: ignore[call-overload]
            int(d["n_moves"]),  # type: ignore[call-overload]
            int(d["n_shots"]),  # type: ignore[call-overload]
        )


def fit_xt(
    move_start: tuple[ArrayLike, ArrayLike],
    move_end: tuple[ArrayLike, ArrayLike],
    move_success: ArrayLike,
    shot_xy: tuple[ArrayLike, ArrayLike],
    shot_goal: ArrayLike,
    *,
    nx: int = 16,
    ny: int = 12,
    tol: float = 1e-7,
    max_iter: int = 200,
) -> XTGrid:
    n = nx * ny
    start = cell_index(*move_start, nx, ny)
    end = cell_index(*move_end, nx, ny)
    ok = np.asarray(move_success, bool)
    shots = cell_index(*shot_xy, nx, ny)
    goals = np.asarray(shot_goal, bool)

    n_moves = np.bincount(start, minlength=n).astype(float)
    n_shots = np.bincount(shots, minlength=n).astype(float)
    n_goals = np.bincount(shots[goals], minlength=n).astype(float)
    actions = n_moves + n_shots
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.where(actions > 0, n_shots / actions, 0.0)
        m = np.where(actions > 0, n_moves / actions, 0.0)
        g = np.where(n_shots > 0, n_goals / n_shots, 0.0)
        counts = np.zeros((n, n))
        np.add.at(counts, (start[ok], end[ok]), 1.0)
        transition = np.where(n_moves[:, None] > 0, counts / n_moves[:, None], 0.0)

    xt = np.zeros(n)
    iterations = 0
    for iterations in range(1, max_iter + 1):  # noqa: B007 (used after the loop)
        new = s * g + m * (transition @ xt)
        delta = float(np.max(np.abs(new - xt)))
        xt = new
        if delta < tol:
            break
    return XTGrid(
        nx,
        ny,
        xt.reshape(ny, nx),
        s.reshape(ny, nx),
        g.reshape(ny, nx),
        m.reshape(ny, nx),
        iterations,
        len(start),
        len(shots),
    )
