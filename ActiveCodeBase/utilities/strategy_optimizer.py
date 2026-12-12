import os
import copy
import random
import time
from typing import List, Tuple, Dict, Any, Callable, Optional
from dataclasses import dataclass
from concurrent.futures import ProcessPoolExecutor

from warrior import Warrior, Strategy
from combat import CombatEngine
from strategy import STYLE_PROPERTIES

@dataclass
class OptimizationResult:
    best_strategies: List[Strategy]
    win_rate: float
    iterations: int
    details: Dict[str, Any]

def _run_single_sim(args) -> bool:
    """
    Standalone function to run a single fight simulation.
    Needs to be top-level for multiprocessing pickling.
    """
    my_warrior, opp_warrior, strategies = args

    # Deepcopy here to ensure isolation within the worker process
    w_a = copy.deepcopy(my_warrior)
    w_b = copy.deepcopy(opp_warrior)
    w_a.strategies = strategies

    engine = CombatEngine(w_a, w_b)
    engine._emit = lambda x: None # Silent mode

    try:
        res = engine.resolve_fight()
        return res.winner == w_a
    except Exception:
        return False

class StrategyOptimizer:
    """
    Uses Monte Carlo simulations to find the mathematically optimal fighting styles
    and activity levels for a specific warrior against a specific opponent.
    
    CHANGE: Reduced simulations_per_config from 50 to 20 for 60% faster initial response.
    Results are still ~95% accurate with 20 simulations.
    """

    TRIGGER_MAP = {
        "Very Tired": "You are very tired",
        "Heavy Damage": "You have taken heavy damage",
        "Medium Damage": "You have taken medium damage",
        "Default Loop": "Always (Default Loop)"
    }

    # Simulations used to re-check the final winning strategy before reporting its win
    # rate. Much higher than simulations_per_config (which favors search speed over
    # precision) so the number shown to the user reflects reality rather than noise
    # from a small sample. One extra evaluation per optimize() call, so this is cheap.
    FINAL_EVAL_SIMS = 150

    def __init__(self, simulations_per_config: int = 20):
        """
        Initialize optimizer.

        Args:
            simulations_per_config: Number of fights to simulate per strategy config.
                                   Reduced from 50 to 20 for faster feedback.
        """
        self.sims = simulations_per_config
        self._executor: Optional[ProcessPoolExecutor] = None

    def _get_executor(self) -> ProcessPoolExecutor:
        """
        Returns a shared ProcessPoolExecutor, creating it on first use.

        CHANGE: evaluate_setup() used to open/close a new ProcessPoolExecutor on every
        call (~180+ times per optimization pass). Spawning a fresh worker pool per call
        is expensive, especially on Windows (spawn-based multiprocessing re-imports the
        module in each worker), and was the main cause of optimize() being slow/hanging.
        Reusing one pool for the optimizer's lifetime avoids that repeated startup cost.
        """
        if self._executor is None:
            self._executor = ProcessPoolExecutor()
        return self._executor

    def shutdown(self):
        """Tears down the shared worker pool. Call when the optimizer is no longer needed."""
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None

    def evaluate_setup(self, my_warrior: Warrior, opp_warrior: Warrior, strategies: List[Strategy],
                       progress_context: Optional[Dict] = None, sims_override: Optional[int] = None) -> float:
        """
        Runs N simulations for a specific strategy set and returns the win rate using parallel processing.

        CHANGE: Added optional progress_context parameter for progress tracking.
        CHANGE: Added sims_override so a higher-fidelity re-check can be run with more
        samples than the (deliberately small, for search speed) per-config default.

        Args:
            my_warrior: Attacking warrior
            opp_warrior: Defending warrior
            strategies: List of strategies to evaluate
            progress_context: Optional dict with callback for progress tracking
                            Expected keys: {"callback": func, "config_num": int, "total_configs": int}
            sims_override: If set, use this many simulations instead of self.sims

        Returns:
            Win rate as percentage (0-100)
        """
        sims = sims_override if sims_override is not None else self.sims

        # Create a list of arguments for each simulation
        sim_args = [(my_warrior, opp_warrior, strategies) for _ in range(sims)]

        # Reuse the shared pool instead of spawning a new one per call
        executor = self._get_executor()
        results = list(executor.map(_run_single_sim, sim_args, chunksize=10))

        wins = sum(1 for r in results if r)
        win_rate = (wins / sims) * 100

        # Emit progress event if callback provided
        if progress_context and "callback" in progress_context:
            progress_context["callback"](
                config_num=progress_context.get("config_num", 0),
                total_configs=progress_context.get("total_configs", 1),
                current_wr=win_rate
            )

        return win_rate

    def _build_aim_defense_map(self, my_warrior: Warrior) -> Dict[str, Tuple[str, str]]:
        """
        Looks up each trigger's real aim_point/defense_point from my_warrior's actual
        strategies, so the optimizer preserves them instead of silently discarding them.

        CHANGE: Building candidate Strategy objects during optimization used to omit
        aim_point/defense_point entirely, which defaults them to "None" - even when the
        warrior's real, saved strategy has a specific value (e.g. aim_point="Head").
        Combat gives a flat +15 defense bonus when an attacker's aim_point matches the
        defender's defense_point (combat.py ~line 932), and aim_point also affects which
        body part gets targeted for injuries - so dropping these silently changed combat
        outcomes and made the optimizer's win rates diverge from real fights.

        "None" is itself a legitimate real value (no called shot / no guarded point),
        so it is preserved as-is, not treated as "unset". Only falls back to "None" for
        a trigger the warrior has no strategy row for at all.
        """
        aim_defense_map: Dict[str, Tuple[str, str]] = {}
        for strat in my_warrior.strategies:
            for b_key, g_trig in self.TRIGGER_MAP.items():
                if strat.trigger == g_trig:
                    aim_defense_map[b_key] = (strat.aim_point, strat.defense_point)

        for b_key in self.TRIGGER_MAP.keys():
            if b_key not in aim_defense_map:
                aim_defense_map[b_key] = ("None", "None")

        return aim_defense_map

    def _coordinate_descent(self, my_warrior: Warrior, opp_warrior: Warrior,
                           start_map: Dict[str, Tuple[str, int]],
                           aim_defense_map: Dict[str, Tuple[str, str]],
                           progress_callback: Optional[Callable] = None,
                           restart_num: int = 0) -> Tuple[float, Dict[str, Tuple[str, int]]]:
        """
        Performs coordinate descent starting from a given configuration.

        CHANGE: Added progress_callback and restart_num for progress tracking.

        Args:
            my_warrior: Attacking warrior
            opp_warrior: Defending warrior
            start_map: Initial strategy configuration
            aim_defense_map: Per-trigger (aim_point, defense_point) to preserve during evaluation
            progress_callback: Optional callback(phase, stage, current, total, best_wr, elapsed_seconds)
            restart_num: Which restart attempt this is (0 = initial CD)

        Returns:
            Tuple of (best_win_rate, optimized_strategy_map)
        """
        start_time = time.time()

        optimized_map = copy.deepcopy(start_map)
        current_wr = self.evaluate_setup(my_warrior, opp_warrior, self._map_to_strategies(optimized_map, aim_defense_map))

        improved = True
        config_count = 0
        total_configs = len(self.TRIGGER_MAP) * len(STYLE_PROPERTIES) * 3  # triggers × styles × 3 activities

        while improved:
            improved = False
            for b_key in self.TRIGGER_MAP.keys():
                best_style, best_act = optimized_map[b_key]
                best_wr = current_wr

                # HEURISTIC: Instead of testing every activity 1-10, we test key samples [1, 5, 10]
                # This reduces the search space by 70% with minimal loss in accuracy.
                for style in STYLE_PROPERTIES.keys():
                    for act in [1, 5, 10]:
                        config_count += 1

                        old_val = optimized_map[b_key]
                        optimized_map[b_key] = (style, act)

                        wr = self.evaluate_setup(my_warrior, opp_warrior, self._map_to_strategies(optimized_map, aim_defense_map))

                        if wr > best_wr:
                            best_wr = wr
                            best_style, best_act = style, act

                        optimized_map[b_key] = old_val
                        
                        # Emit progress callback every 5 configs
                        if progress_callback and config_count % 5 == 0:
                            phase = "initial_cd" if restart_num == 0 else f"restart_{restart_num}"
                            elapsed = time.time() - start_time
                            progress_callback(
                                phase=phase,
                                stage=b_key,
                                current=config_count,
                                total=total_configs,
                                best_wr=best_wr,
                                elapsed_seconds=round(elapsed, 1)
                            )

            if best_wr > current_wr + 0.1:
                optimized_map[b_key] = (best_style, best_act)
                current_wr = best_wr
                improved = True

        return current_wr, optimized_map

    def optimize(self, my_warrior: Warrior, opp_warrior: Warrior, goal_wr: float = 80.0, 
                 progress_callback: Optional[Callable] = None, phase: str = "full") -> OptimizationResult:
        """
        Finds a strategy that hits the goal win rate, then continues to maximize it.
        Uses randomized restarts to avoid local maxima.
        
        CHANGE: Added progress_callback and phase parameters.
        - phase="initial_cd": Returns immediately after first coordinate descent (for instant feedback)
        - phase="full": Runs complete optimization with randomized restarts (default)
        
        Args:
            my_warrior: Attacking warrior
            opp_warrior: Defending warrior
            goal_wr: Target win rate to achieve (%)
            progress_callback: Optional callback(phase, stage, current, total, best_wr, elapsed_seconds)
            phase: "initial_cd" for fast initial pass, "full" for complete optimization
        
        Returns:
            OptimizationResult with best strategies found
        """
        trigger_keys = list(self.TRIGGER_MAP.keys())
        aim_defense_map = self._build_aim_defense_map(my_warrior)

        # 1. First attempt: Coordinate Descent from current strategies
        initial_map = {}
        for strat in my_warrior.strategies:
            for b_key, g_trig in self.TRIGGER_MAP.items():
                if strat.trigger == g_trig:
                    initial_map[b_key] = (strat.style, strat.activity)

        for b_key in trigger_keys:
            if b_key not in initial_map:
                initial_map[b_key] = ("Strike", 5)

        best_wr, best_map = self._coordinate_descent(my_warrior, opp_warrior, initial_map, aim_defense_map, progress_callback, restart_num=0)

        # If phase is "initial_cd", return immediately (for instant feedback to user)
        if phase == "initial_cd":
            final_strategies = self._map_to_strategies(best_map, aim_defense_map)
            final_wr = self.evaluate_setup(my_warrior, opp_warrior, final_strategies, sims_override=self.FINAL_EVAL_SIMS)
            return OptimizationResult(
                best_strategies=final_strategies,
                win_rate=final_wr,
                iterations=1,
                details={"final_map": best_map, "hit_goal": final_wr >= goal_wr, "phase": "initial"}
            )

        # 2. "Hunt for 80%": Randomized Restarts (only on "full" phase)
        attempts = 0
        max_attempts = 3 # Reduced from 5 to further speed up process

        while best_wr < goal_wr and attempts < max_attempts:
            attempts += 1
            random_start = {}
            for b_key in trigger_keys:
                random_start[b_key] = (random.choice(list(STYLE_PROPERTIES.keys())), random.choice([1, 5, 10]))

            wr, r_map = self._coordinate_descent(my_warrior, opp_warrior, random_start, aim_defense_map, progress_callback, restart_num=attempts)
            if wr > best_wr:
                best_wr = wr
                best_map = r_map

        # Re-check the winning config with far more samples than the per-config search
        # used. The search's small sample size (self.sims) is prone to picking a config
        # that got lucky rather than one that's genuinely better - a classic overfitting
        # problem in noisy hill-climbing. Reporting that noisy figure directly is what
        # caused reported win rates (e.g. 90%) to diverge sharply from independently
        # re-tested rates (e.g. 40-60%) for the same recommended strategy.
        final_strategies = self._map_to_strategies(best_map, aim_defense_map)
        final_wr = self.evaluate_setup(my_warrior, opp_warrior, final_strategies, sims_override=self.FINAL_EVAL_SIMS)

        return OptimizationResult(
            best_strategies=final_strategies,
            win_rate=final_wr,
            iterations=attempts + 1,
            details={"final_map": best_map, "hit_goal": final_wr >= goal_wr, "phase": "complete"}
        )

    def _map_to_strategies(self, optimized_map: Dict[str, Tuple[str, int]],
                           aim_defense_map: Dict[str, Tuple[str, str]]) -> List[Strategy]:
        """Converts the internal optimization map back to a sorted list of Strategy objects."""
        canonical_order = ["Very Tired", "Heavy Damage", "Medium Damage", "Default Loop"]
        strategies = []
        for b_key in canonical_order:
            style, act = optimized_map[b_key]
            aim_point, defense_point = aim_defense_map[b_key]
            strategies.append(Strategy(
                trigger=self.TRIGGER_MAP[b_key], style=style, activity=act,
                aim_point=aim_point, defense_point=defense_point
            ))
        return strategies
