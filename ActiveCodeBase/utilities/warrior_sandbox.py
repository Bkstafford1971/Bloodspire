import os
import json
import glob
import random
import copy
from typing import List, Tuple, Dict, Any
from dataclasses import dataclass

from warrior import Warrior, Strategy
from combat import CombatEngine
from warrior_analyzer import WarriorLoader, BlueprintEngine, CombatHeuristics

@dataclass
class SimResult:
    winner_name: str
    loser_name: str
    minutes: int
    winner_hp_pct: float
    loser_hp_pct: float
    loser_died: bool

class LeagueLoader:
    """Loads opponent data from league save files."""
    def __init__(self, league_dir: str):
        self.league_dir = league_dir
        self.teams_cache: Dict[int, Dict] = {}

    def load_turn_teams(self, turn: str):
        """Load all team uploads for a specific turn."""
        # Ensure turn is zero-padded to 4 digits (e.g., "43" -> "0043")
        turn_padded = turn.zfill(4)
        turn_dir = os.path.join(self.league_dir, f"turn_{turn_padded}")
        if not os.path.exists(turn_dir):
            print(f"Warning: Turn directory {turn_dir} not found.")
            return

        upload_files = glob.glob(os.path.join(turn_dir, "upload_*.json"))
        for file in upload_files:
            try:
                with open(file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    team_id = data.get("team_id")
                    if team_id:
                        self.teams_cache[team_id] = data
            except Exception as e:
                print(f"Error loading {file}: {e}")

    def get_warrior(self, team_id: int, warrior_name: str) -> Warrior:
        """Retrieve a specific warrior from a team."""
        team_data = self.teams_cache.get(team_id)
        if not team_data:
            raise ValueError(f"Team {team_id} not found in cache. Did you load the turn?")

        # The upload JSONs have warriors nested inside the 'team' object
        team_info = team_data.get("team", {})
        warriors = team_info.get("warriors", [])
        for w_data in warriors:
            if w_data.get("name") == warrior_name:
                return Warrior.from_dict(w_data)

        raise ValueError(f"Warrior {warrior_name} not found in team {team_id}.")

    def get_recent_opponents(self, player_dir: str, team_id: int, warrior_name: str, turn: str) -> List[Tuple[str, int]]:
        """
        Identify opponents fought by the warrior in the specified turn.
        Reads from: C:\BloodspirePlaytestArena\results\team_XXXX_turn_XXXX.json
        """
        result_file = os.path.join(player_dir, "results", f"team_{team_id:04d}_turn_{turn}.json")
        if not os.path.exists(result_file):
            print(f"Warning: Result file {result_file} not found.")
            return []

        try:
            with open(result_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                bouts = data.get("bouts", [])
                opponents = []
                for bout in bouts:
                    if bout.get("warrior_name") == warrior_name:
                        opponents.append((bout.get("opponent_name"), bout.get("opponent_team_id")))
                return opponents
        except Exception as e:
            print(f"Error reading result file {result_file}: {e}")
            return []

class WarriorSandbox:
    """Orchestrates A/B simulations to validate strategy recommendations."""
    def __init__(self, player_dir: str, league_dir: str):
        self.player_dir = player_dir
        self.league_dir = league_dir
        self.loader = WarriorLoader(player_dir)
        self.league = LeagueLoader(league_dir)
        self.heuristics = CombatHeuristics()

    def run_ab_test(self, warrior_name: str, team_id: int, sims_per_match: int = 10) -> Dict[str, Any]:
        if sims_per_match <= 0:
            raise ValueError("sims_per_match must be at least 1.")
        # 1. Setup
        turn = self.loader.get_current_turn()
        all_warriors = self.loader.load_all_warriors()
        target_warrior = next((w for w in all_warriors if w.name == warrior_name), None)

        if not target_warrior:
            raise ValueError(f"Warrior {warrior_name} not found in player directory.")

        # Get recommended blueprint
        findings, identity_data = self.heuristics.analyze(target_warrior)
        identity = identity_data.get("identity", "Standard Combatant")
        blueprint = BlueprintEngine.get_recommended_blueprint(target_warrior, identity, findings)

        # Load turn data for opponents
        self.league.load_turn_teams(turn)

        # Get recent opponents
        opponents = self.league.get_recent_opponents(self.player_dir, team_id, warrior_name, turn)
        if not opponents:
            raise ValueError(f"No recent bouts found for {warrior_name} in turn {turn}. Check if the result file exists in {self.player_dir}\\results\\.")

        overall_baseline_wins = 0
        overall_blueprint_wins = 0
        total_matches = 0
        results_summary = []

        for opp_name, opp_team_id in opponents:
            try:
                opp_warrior = self.league.get_warrior(opp_team_id, opp_name)
            except ValueError as e:
                print(f"Skipping {opp_name}: {e}")
                continue

            # Test A: Baseline (Current Strategies)
            baseline_wins = 0
            for _ in range(sims_per_match):
                w_a = copy.deepcopy(target_warrior)
                w_b = copy.deepcopy(opp_warrior)
                engine = CombatEngine(w_a, w_b)
                res = engine.resolve_fight()
                if res.winner == w_a:
                    baseline_wins += 1

            # Test B: Blueprint (Recommended Strategies)
            blueprint_wins = 0
            for _ in range(sims_per_match):
                w_a = copy.deepcopy(target_warrior)
                new_strats = []

                # MUST apply triggers in the exact priority order the combat engine reads them
                canonical_order = ["Very Tired", "Heavy Damage", "Medium Damage", "Default Loop"]
                for trig in canonical_order:
                    if trig not in blueprint:
                        continue

                    style, act = blueprint[trig]
                    game_trigger = trig
                    if trig == "Very Tired": game_trigger = "You are very tired"
                    elif trig == "Heavy Damage": game_trigger = "You have taken heavy damage"
                    elif trig == "Medium Damage": game_trigger = "You have taken medium damage"
                    elif trig == "Default Loop": game_trigger = "Always (Default Loop)"

                    new_strats.append(Strategy(trigger=game_trigger, style=style, activity=act, aim_point="None", defense_point="None"))

                w_a.strategies = new_strats
                w_b = copy.deepcopy(opp_warrior)
                engine = CombatEngine(w_a, w_b)
                res = engine.resolve_fight()
                if res.winner == w_a:
                    blueprint_wins += 1

            win_rate_a = (baseline_wins / sims_per_match) * 100
            win_rate_b = (blueprint_wins / sims_per_match) * 100
            delta = win_rate_b - win_rate_a

            results_summary.append({
                "opponent": opp_name,
                "baseline": win_rate_a,
                "blueprint": win_rate_b,
                "delta": delta
            })

            overall_baseline_wins += baseline_wins
            overall_blueprint_wins += blueprint_wins
            total_matches += 1

        if total_matches == 0:
            raise ValueError("No valid opponents were found in the league data to run simulations against.")

        total_sims = total_matches * sims_per_match
        final_baseline_wr = (overall_baseline_wins / total_sims) * 100
        final_blueprint_wr = (overall_blueprint_wins / total_sims) * 100
        final_delta = final_blueprint_wr - final_baseline_wr

        verdict = "NEUTRAL"
        if final_delta > 5: verdict = "HIGH IMPACT"
        elif final_delta > 0: verdict = "MODEST GAIN"
        elif final_delta < -5: verdict = "REGRESSION"

        return {
            "warrior_name": target_warrior.name,
            "identity": identity,
            "blueprint": blueprint,
            "results": results_summary,
            "final_baseline_wr": final_baseline_wr,
            "final_blueprint_wr": final_blueprint_wr,
            "final_delta": final_delta,
            "verdict": verdict
        }

def main():
    player_dir = r"C:\BloodspirePlaytestArena"
    league_dir = r"C:\BPClone_ClaudeProdCurrent\saves\league"

    sandbox = WarriorSandbox(player_dir, league_dir)
    try:
        res = sandbox.run_ab_test(warrior_name="RUUBOLM KRASK", team_id=42)
        print(f"Analysis for {res['warrior_name']}: {res['verdict']} (Delta: {res['final_delta']:.2f}%)")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    main()
