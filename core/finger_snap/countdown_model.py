"""倒计时领域模型：状态、决策上下文、效果/阶段常量与地图状态转移。

本模块只承载评估器、DP 和 Rust 采样包装共同使用的纯数据与规则，不依赖它们
中的任何一个；评估器保留同名 re-export 兼容旧 import，新代码应直接从这里导入。
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Mapping, Optional


EFFECT_SPREAD = 1
EFFECT_BONUS = 2
EFFECT_ADJACENT = 3
EFFECT_SELECT = 4
EFFECT_RANDOM_INFECT = 5
EFFECT_NOTHING = 6
ALL_EFFECTS = tuple(range(1, 7))


PHASE_EFFECT = "effect"
PHASE_TARGET = "target"
PHASE_PATH = "path"
PHASE_TERMINAL = "terminal"


# 路径节点只获得极小的偏好补正：用于区分几乎等价的 MC 结果，不覆盖实际 CD 收益。
PATH_SCORE_BONUS_FIELD = {
    "reward": "path_reward_bonus", "reward2": "path_reward_bonus",
    "event": "path_event_bonus",
    "trade": "path_trade_bonus", "trade2": "path_trade_bonus",
    "adventure": "path_adventure_bonus",
    "bugevent": "path_bugevent_bonus",
}


@dataclass(frozen=True, slots=True)
class CountdownState:
    """一张地图内的完整事实状态。"""

    node_idx: int
    infected: int
    countdown: int
    cheat_rem: int
    reroll_rem: int


@dataclass(frozen=True, slots=True)
class DecisionContext:
    """当前需要用户或策略作出的单一决策。"""

    phase: str
    state: CountdownState
    observed_effect: Optional[int] = None
    locked_effect: Optional[int] = None


@dataclass(slots=True)
class MCSampleStats:
    """常数空间的在线样本统计；不会在 200 条处截断。"""

    count: int = 0
    total: float = 0.0
    total_sq: float = 0.0
    wins: int = 0
    target_count: int = 0
    minimum: float = math.inf
    maximum: float = -math.inf

    def append(self, value: float, target: Optional[float] = None) -> None:
        value = float(value)
        self.count += 1
        self.total += value
        self.total_sq += value * value
        self.minimum = min(self.minimum, value)
        self.maximum = max(self.maximum, value)
        if target is not None:
            self.target_count += 1
            self.wins += int(value >= target)

    @property
    def mean(self) -> float:
        return self.total / self.count if self.count else float("-inf")

    @property
    def std(self) -> float:
        if self.count < 2:
            return 0.0
        variance = (self.total_sq - self.total * self.total / self.count) / (self.count - 1)
        return max(variance, 0.0) ** 0.5

    @property
    def win_rate(self) -> Optional[float]:
        return self.wins / self.target_count if self.target_count else None


@dataclass(frozen=True, slots=True)
class MCConfig:
    """当前状态控制与独立评价预算。"""

    control_rollouts: int = 10_000
    evaluation_rollouts: int = 10_000
    min_visits: int = 2000
    epsilon_start: float = 0.35
    epsilon_end: float = 0.03
    seed: int = 20260802
    win_rate_noise_floor_percent: float = 0.2
    path_reward_bonus: float = 0.0008
    path_event_bonus: float = 0.0004
    path_trade_bonus: float = 0.0003
    path_adventure_bonus: float = 0.0002
    path_bugevent_bonus: float = 0.0001

    def normalized(self) -> "MCConfig":
        return MCConfig(
            control_rollouts=max(1, int(self.control_rollouts)),
            evaluation_rollouts=max(1, int(self.evaluation_rollouts)),
            min_visits=max(1, int(self.min_visits)),
            epsilon_start=min(max(float(self.epsilon_start), 0.0), 1.0),
            epsilon_end=min(max(float(self.epsilon_end), 0.0), 1.0),
            seed=int(self.seed),
            win_rate_noise_floor_percent=min(
                max(float(self.win_rate_noise_floor_percent), 0.0), 100.0),
            path_reward_bonus=float(self.path_reward_bonus),
            path_event_bonus=float(self.path_event_bonus),
            path_trade_bonus=float(self.path_trade_bonus),
            path_adventure_bonus=float(self.path_adventure_bonus),
            path_bugevent_bonus=float(self.path_bugevent_bonus),
        )


@dataclass(frozen=True, slots=True)
class MCRecommendation:
    """同一批结构化结果同时驱动日志、图例和按钮推荐。"""

    context: DecisionContext
    reports: Mapping[object, MCSampleStats]
    recommended_action: object
    highest_win_action: object
    control_rollouts: int
    evaluation_rollouts: int
    win_reports: Optional[Mapping[object, MCSampleStats]] = None


class CountdownMap:
    """DAG 地图与唯一的业务状态转移实现。"""

    def __init__(self, nodes: Iterable[Mapping], edges: Mapping[int, Iterable[int]],
                 start_idx: int, infected_indices: Iterable[int], column_tolerance: float = 30.0):
        copied = [dict(node) for node in nodes]
        self.nodes = tuple(copied)
        self.node_map = {int(node["idx"]): node for node in copied}
        if len(self.node_map) != len(copied):
            raise ValueError("节点 idx 必须唯一")
        if start_idx not in self.node_map:
            raise ValueError(f"起点 #{start_idx} 不存在")
        self.start_idx = int(start_idx)
        self.edges = {idx: tuple(int(dst) for dst in edges.get(idx, ())) for idx in self.node_map}
        for src, targets in self.edges.items():
            unknown = [dst for dst in targets if dst not in self.node_map]
            if unknown:
                raise ValueError(f"节点 #{src} 指向不存在节点 {unknown}")
        self.initial_infected = sum(1 << idx for idx in set(map(int, infected_indices)) if idx in self.node_map)

        ordered = sorted(self.nodes, key=lambda node: (float(node["cx"]), float(node.get("cy", 0))))
        self.columns = {}
        column, previous_x = 0, None
        for node in ordered:
            x = float(node["cx"])
            if previous_x is not None and x - previous_x > column_tolerance:
                column += 1
            self.columns[int(node["idx"])] = column
            previous_x = x

        self.destroy_masks = {}
        for node_idx, node_column in self.columns.items():
            self.destroy_masks[node_idx] = sum(
                1 << other for other, other_column in self.columns.items()
                if other_column <= node_column)
        node_mask = sum(1 << idx for idx in self.node_map)
        self.future_masks = {
            idx: node_mask & ~destroyed
            for idx, destroyed in self.destroy_masks.items()
        }

        predecessors = defaultdict(set)
        for src, targets in self.edges.items():
            for target in targets:
                predecessors[target].add(src)
        self.neighbors = {
            idx: tuple(sorted(set(self.edges[idx]) | predecessors[idx]))
            for idx in self.node_map
        }
        self.neighbor_masks = {
            idx: sum(1 << neighbor for neighbor in neighbors)
            for idx, neighbors in self.neighbors.items()
        }
        self._effect_actions = {
            (effect, has_cheat, has_reroll): tuple(
                ["keep"]
                + ([("cheat", candidate) for candidate in ALL_EFFECTS
                    if candidate != effect] if has_cheat else [])
                + (["reroll"] if has_reroll else []))
            for effect in ALL_EFFECTS
            for has_cheat in (False, True)
            for has_reroll in (False, True)
        }
        self._longest_steps = {}

    def initial_state(self, cheat: int, reroll: int, countdown: int = 15) -> CountdownState:
        return CountdownState(self.start_idx, self.initial_infected, int(countdown),
                              max(0, int(cheat)), max(0, int(reroll)))

    def is_terminal(self, state: CountdownState) -> bool:
        return not self.edges.get(state.node_idx)

    def path_options(self, state: CountdownState) -> tuple[int, ...]:
        return self.edges.get(state.node_idx, ())

    def legal_actions(self, context: DecisionContext) -> tuple:
        state = context.state
        if context.phase == PHASE_EFFECT:
            if context.observed_effect not in ALL_EFFECTS:
                raise ValueError("效果决策阶段必须有已观察效果")
            return self._effect_actions[
                (context.observed_effect, bool(state.cheat_rem), bool(state.reroll_rem))]
        if context.phase == PHASE_TARGET:
            return self.infection_targets(state)
        return self.path_options(state) if context.phase == PHASE_PATH else ()

    def active_infected_count(self, state: CountdownState) -> int:
        return (state.infected & self.future_masks[state.node_idx]).bit_count()

    def infection_targets(self, state: CountdownState) -> tuple[int, ...]:
        available = self.future_masks[state.node_idx] & ~state.infected
        targets = []
        while available:
            bit = available & -available
            targets.append(bit.bit_length() - 1)
            available ^= bit
        return tuple(targets)

    def settle_effect(self, state: CountdownState, effect: int, rng: random.Random,
                      target: Optional[int] = None) -> CountdownState:
        """结算不依赖路径的效果；对症效果留到选路时结算。"""
        if effect not in ALL_EFFECTS:
            raise ValueError(f"未知效果: {effect}")
        if effect == EFFECT_ADJACENT:
            return state

        mask, countdown = state.infected, state.countdown
        destroyed = self.destroy_masks[state.node_idx]
        if effect == EFFECT_BONUS:
            countdown += (mask & ~destroyed).bit_count()
        elif effect == EFFECT_SELECT:
            if target not in self.infection_targets(state):
                raise ValueError(f"节点 #{target} 不是可用的慈怀目标")
            mask |= 1 << target
        elif effect == EFFECT_RANDOM_INFECT:
            candidates = self.infection_targets(state)
            if candidates:
                mask |= 1 << candidates[rng.randrange(len(candidates))]
        elif effect == EFFECT_SPREAD:
            base_mask = mask
            sources = base_mask & self.future_masks[state.node_idx]
            while sources:
                source_bit = sources & -sources
                source = source_bit.bit_length() - 1
                candidates = (self.neighbor_masks[source]
                              & self.future_masks[state.node_idx] & ~base_mask)
                if candidates:
                    selected = rng.randrange(candidates.bit_count())
                    for _ in range(selected):
                        candidates &= candidates - 1
                    mask |= candidates & -candidates
                sources ^= source_bit
        return CountdownState(state.node_idx, mask, countdown,
                              state.cheat_rem, state.reroll_rem)

    def move(self, state: CountdownState, next_node: int,
             locked_effect: Optional[int] = None) -> CountdownState:
        """按“效果→移动判分→销毁目标列”的顺序完成一次移动。"""
        if next_node not in self.path_options(state):
            raise ValueError(f"节点 #{next_node} 不是当前可选路径")
        mask = state.infected
        if locked_effect == EFFECT_ADJACENT:
            already_destroyed = self.destroy_masks[state.node_idx]
            mask |= sum(1 << neighbor for neighbor in self.neighbors[next_node]
                        if not (already_destroyed >> neighbor) & 1)
        countdown = state.countdown + (1 if (mask >> next_node) & 1 else -3)
        return CountdownState(next_node, mask & ~self.destroy_masks[next_node], countdown,
                              state.cheat_rem, state.reroll_rem)

    def longest_steps_from(self, node_idx: int) -> int:
        if node_idx in self._longest_steps:
            return self._longest_steps[node_idx]
        visiting = set()

        def visit(node: int) -> int:
            if node in self._longest_steps:
                return self._longest_steps[node]
            if node in visiting:
                raise ValueError("地图包含环，倒计时模拟仅支持 DAG")
            visiting.add(node)
            value = 0 if not self.edges[node] else 1 + max(visit(dst) for dst in self.edges[node])
            visiting.remove(node)
            self._longest_steps[node] = value
            return value

        return visit(node_idx)


__all__ = [
    "ALL_EFFECTS", "CountdownMap", "CountdownState", "DecisionContext",
    "EFFECT_ADJACENT", "EFFECT_BONUS", "EFFECT_NOTHING", "EFFECT_RANDOM_INFECT",
    "EFFECT_SELECT", "EFFECT_SPREAD",
    "MCConfig", "MCRecommendation", "MCSampleStats", "PATH_SCORE_BONUS_FIELD",
    "PHASE_EFFECT", "PHASE_PATH", "PHASE_TARGET", "PHASE_TERMINAL",
]
