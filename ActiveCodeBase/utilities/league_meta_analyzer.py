import os
import json
import glob
from collections import defaultdict
from typing import List, Tuple, Dict, Any

# Import game logic and loaders
from warrior import Warrior, Strategy
from warrior_sandbox import LeagueLoader, WarriorLoader

class MetaAnalyzer:
    """
    Mines league results to identify winning strategy combinations across
    different races, armors, and opposing styles.
    """

    TRIGGER_MAP = {
        "Very Tired": "You are very tired",
        "Heavy Damage": "You have taken heavy damage",
        "Medium Damage": "You have taken medium damage",
        "Default Loop": "Always (Default Loop)"
    }

    def __init__(self, player_dir: str, league_dir: str):
        self.player_dir = player_dir
        self.league_dir = league_dir
        self.league_loader = LeagueLoader(league_dir)
        self.player_loader = WarriorLoader(player_dir)

        # stats[trigger][my_style][opp_attr_val][result]
        self.stats = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: {'win': 0, 'loss': 0})))

        # race_stats[my_race][trigger][(style, activity)][result]
        self.race_stats = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: {'win': 0, 'loss': 0})))

    def _get_strategy_details(self, warrior: Warrior, blueprint_key: str) -> Tuple[str, int]:
        """Finds the style and activity used for a specific blueprint trigger key."""
        game_trigger = self.TRIGGER_MAP.get(blueprint_key)
        for strat in warrior.strategies:
            if strat.trigger == game_trigger:
                return strat.style, strat.activity

        if blueprint_key != "Default Loop":
            return self._get_strategy_details(warrior, "Default Loop")

        return "Unknown", 5

    def _get_strategy_for_trigger(self, warrior: Warrior, blueprint_key: str) -> str:
        """Finds the style used for a specific blueprint trigger key."""
        return self._get_strategy_details(warrior, blueprint_key)[0]

    def process_turn(self, turn: str):
        """Processes all result files for a given turn."""
        self.league_loader.load_turn_teams(turn)

        result_files = glob.glob(os.path.join(self.player_dir, "results", f"team_*_turn_{turn}.json"))
        league_results_dir = os.path.join(self.league_dir, f"turn_{turn.zfill(4)}")
        if os.path.exists(league_results_dir):
            league_results = glob.glob(os.path.join(league_results_dir, "result_*.json"))
            result_files.extend(league_results)

        if not result_files:
            print(f"No result files found for turn {turn}.")
            return

        print(f"Processing {len(result_files)} result files for turn {turn}...")

        bouts_total = 0
        bouts_skipped = 0
        bouts_processed = 0

        for file_path in result_files:
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            except Exception as e:
                print(f"Error reading {file_path}: {e}")
                continue

            bouts = data.get("bouts", [])
            for bout in bouts:
                bouts_total += 1
                try:
                    my_w_name = bout.get("warrior_name")
                    my_team_id = data.get("team_id")
                    opp_w_name = bout.get("opponent_name")
                    opp_team_id = bout.get("opponent_team_id")

                    my_warrior = None
                    if my_team_id:
                        try:
                            my_warrior = self.league_loader.get_warrior(my_team_id, my_w_name)
                        except:
                            pass

                    if not my_warrior:
                        all_p = self.player_loader.load_all_warriors()
                        my_warrior = next((w for w in all_p if w.name == my_w_name), None)

                    opp_warrior = None
                    if opp_team_id:
                        try:
                            opp_warrior = self.league_loader.get_warrior(opp_team_id, opp_w_name)
                        except:
                            pass

                    if not my_warrior or not opp_warrior:
                        bouts_skipped += 1
                        continue

                    result = bout.get("result", "").upper()
                    if result not in ("WIN", "LOSS"):
                        continue

                    res_key = 'win' if result == 'WIN' else 'loss'

                    for trig_key in self.TRIGGER_MAP.keys():
                        my_style, my_act = self._get_strategy_details(my_warrior, trig_key)
                        my_race = my_warrior.race.name

                        self.race_stats[my_race][trig_key][(my_style, my_act)][res_key] += 1

                        opp_race = opp_warrior.race.name
                        self.stats[trig_key][my_style][f"RACE:{opp_race}"][res_key] += 1

                        opp_armor = opp_warrior.armor or "None"
                        self.stats[trig_key][my_style][f"ARMOR:{opp_armor}"][res_key] += 1

                        opp_def_style = self._get_strategy_for_trigger(opp_warrior, "Default Loop")
                        self.stats[trig_key][my_style][f"STYLE:{opp_def_style}"][res_key] += 1

                    bouts_processed += 1

                except Exception as e:
                    bouts_skipped += 1
                    continue

        print(f"  - Bouts: Total={bouts_total}, Processed={bouts_processed}, Skipped={bouts_skipped}")

    def get_best_strategies_per_race(self) -> Dict[str, Dict[str, Any]]:
        """Finds the top performing style/activity for each race per trigger using a weighted win rate to penalize small samples."""
        race_report = {}
        for race, triggers in self.race_stats.items():
            race_report[race] = {}
            for trig_key, options in triggers.items():
                best_style = "N/A"
                best_act = "N/A"
                best_weighted_wr = -1.0
                best_raw_wr = 0.0
                best_sample = 0

                for (style, act), counts in options.items():
                    wins = counts['win']
                    losses = counts['loss']
                    total = wins + losses
                    if total < 1: continue

                    raw_wr = (wins / total * 100)

                    # Bayesian-inspired weighted win rate to prioritize popularity and success
                    # Prior: assume 50% win rate with a weight of 5 fights
                    weighted_wr = ((wins + 2.5) / (total + 5)) * 100

                    if weighted_wr > best_weighted_wr:
                        best_weighted_wr = weighted_wr
                        best_raw_wr = raw_wr
                        best_style = style
                        best_act = act
                        best_sample = total

                race_report[race][trig_key] = {
                    "style": best_style,
                    "activity": best_act,
                    "wr": best_raw_wr,
                    "sample": best_sample
                }
        return race_report

    def get_matrix_data(self, trigger: str, attr_prefix: str) -> Dict[str, Any]:
        """Returns data for a matrix as a dictionary instead of printing."""
        if trigger not in self.stats:
            return {}

        trigger_data = self.stats[trigger]
        styles = sorted(trigger_data.keys())
        all_attrs = set()
        for style_data in trigger_data.values():
            for attr in style_data.keys():
                if attr.startswith(attr_prefix):
                    all_attrs.add(attr.replace(attr_prefix, ""))

        sorted_attrs = sorted(list(all_attrs))

        matrix = []
        for style in styles:
            row = {"style": style, "data": {}}
            for attr in sorted_attrs:
                full_attr = attr_prefix + attr
                counts = trigger_data[style].get(full_attr, {'win': 0, 'loss': 0})
                wins = counts['win']
                losses = counts['loss']
                total = wins + losses
                wr = (wins / total * 100) if total > 0 else 0
                row["data"][attr] = {"wr": wr, "wins": wins, "total": total}
            matrix.append(row)

        return {"attrs": sorted_attrs, "matrix": matrix}

    def generate_html_report(self, output_path: str):
        """Generates a visually appealing HTML report of the analysis."""
        import datetime
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        html = f'''
        <!DOCTYPE html>
        <html lang="en">
        <head>
            <meta charset="UTF-8">
            <title>League Meta Analysis Report</title>
            <style>
                body {{ font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: #f0f2f5; color: #333; padding: 30px; }}
                .container {{ max-width: 1400px; margin: 0 auto; }}
                header {{ background: #1a2a3a; color: white; padding: 25px; margin-bottom: 30px; border-radius: 8px; box-shadow: 0 4px 6px rgba(0,0,0,0.1); }}
                h1 {{ font-size: 26px; margin-bottom: 5px; }}
                .subtitle {{ font-size: 14px; opacity: 0.8; }}
                .guide {{ background: white; padding: 25px; margin-bottom: 30px; border-radius: 8px; border-left: 5px solid #2c5282; box-shadow: 0 2px 10px rgba(0,0,0,0.05); }}
                .guide h2 {{ font-size: 20px; margin-bottom: 15px; color: #1a2a3a; }}
                .guide ul {{ margin-left: 20px; line-height: 1.6; }}

                .race-card-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(350px, 1fr)); gap: 20px; margin-bottom: 50px; }}
                .race-card {{ background: white; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.05); overflow: hidden; }}
                .race-header {{ background: #2c5282; color: white; padding: 15px; font-size: 20px; font-weight: bold; text-align: center; }}
                .race-table {{ width: 100%; border-collapse: collapse; }}
                .race-table th, .race-table td {{ padding: 12px; text-align: left; border-bottom: 1px solid #eee; font-size: 14px; }}
                .race-table th {{ background: #f8fafc; color: #64748b; font-size: 12px; text-transform: uppercase; }}
                .best-val {{ font-weight: bold; color: #2c5282; }}

                .trigger-section {{ margin-bottom: 50px; }}
                .trigger-title {{ background: #1a2a3a; color: white; padding: 10px 20px; border-radius: 8px 8px 0 0; font-size: 22px; }}
                .matrix-container {{ background: white; padding: 20px; border-radius: 0 0 8px 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.05); margin-bottom: 30px; }}
                .matrix-title {{ font-size: 18px; margin: 20px 0 10px 0; color: #4a5568; border-bottom: 1px solid #eee; padding-bottom: 5px; }}
                table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; table-layout: fixed; }}
                th, td {{ padding: 10px; text-align: center; border: 1px solid #e2e8f0; font-size: 13px; }}
                th {{ background: #f8fafc; color: #64748b; font-weight: bold; }}
                .style-col {{ text-align: left; font-weight: bold; background: #f8fafc; width: 180px; }}
                .high-wr {{ background-color: #c6f6d5; color: #22543d; font-weight: bold; }}
                .low-wr {{ background-color: #fff5f5; color: #822727; }}
                .neutral-wr {{ background-color: #edf2f7; }}
            </style>
        </head>
        <body>
            <div class="container">
                <header>
                    <h1>📊 League Meta-Analysis Report</h1>
                    <p class="subtitle">Empirical data mining of fighting style interactions | Generated: {now}</p>
                </header>

                <div class="guide">
                    <h2>📖 How to Read This Analysis</h2>
                    <p>This report identifies which strategies are statistically most successful. We analyze the laegue results to find patterns in winning combinations.</p>
                    <ul>
                        <li><strong>Race-Specific Guides:</strong> The top cards show the most successful (Style, Activity) combinations for each race per trigger.</li>
                        <li><strong>Interaction Matrices:</strong> The tables below show how specific styles perform against opponent traits.</li>
                        <li><strong>Goal:</strong> Look for the highest percentages (Green). These are your "Hard Counters."</li>
                        <li><strong>Warning:</strong> Low percentages (Red) indicate styles that are currently being countered.</li>
                    </ul>
                </div>

                <h2 style="margin-bottom: 20px; color: #1a2a3a;">🏆 Winning Profiles by Race</h2>
                <div class="race-card-grid">
'''
        race_data = self.get_best_strategies_per_race()
        for race in sorted(race_data.keys()):
            html += f'<div class="race-card"><div class="race-header">{race}</div>'
            html += '<table class="race-table"><thead><tr><th>Trigger</th><th>Best Style</th><th>Best Activity</th><th>Win Rate</th></tr></thead><tbody>'

            for trig_key in self.TRIGGER_MAP.keys():
                res = race_data[race].get(trig_key, {"style": "N/A", "activity": "N/A", "wr": 0, "sample": 0})
                wr_str = f"{res['wr']:.1f}%" if res['style'] != "N/A" else "N/A"
                html += f'<tr><td>{trig_key}</td><td class="best-val">{res["style"]}</td><td class="best-val">{res["activity"]}</td><td>{wr_str} ({res["sample"]} fights)</td></tr>'

            html += '</tbody></table></div>'

        html += '</div>'

        # Add the interaction matrices
        html += '<h2 style="margin: 40px 0 20px 0; color: #1a2a3a;">⚔️ Interaction Matrices</h2>'
        for trig_key in self.TRIGGER_MAP.keys():
            html += f'<div class="trigger-section"><div class="trigger-title">Trigger: {trig_key}</div>'

            for attr_prefix in ["RACE:", "ARMOR:", "STYLE:"]:
                data = self.get_matrix_data(trig_key, attr_prefix)
                if not data: continue

                attrs = data["attrs"]
                matrix = data["matrix"]

                label = attr_prefix.strip(':')
                html += f'<div class="matrix-container"><div class="matrix-title">{trig_key} vs {label}</div>'
                html += '<table><thead><tr><th class="style-col">My Style</th>'
                for a in attrs:
                    html += f'<th>{a}</th>'
                html += '</tr></thead><tbody}'

                for row in matrix:
                    html += f'<tr><td class="style-col">{row["style"]}</td>'
                    for a in attrs:
                        cell = row["data"].get(a, {"wr": 0, "wins": 0, "total": 0})
                        wr = cell["wr"]
                        wins = cell["wins"]
                        total = cell["total"]

                        css_class = "neutral-wr"
                        if wr > 60: css_class = "high-wr"
                        elif wr < 40 and total > 0: css_class = "low-wr"

                        html += f'<td class="{css_class}">{wr:>5.1f}%<br><span style="font-size:10px; opacity:0.7;">({wins}/{total})</span></td>'
                    html += '</tr>'

                html += '</tbody></table></div>'
            html += '</div>'

        html += '</div></body></html>'

        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(html)
        print(f"HTML report successfully saved to: {output_path}")

def main():
    player_dir = r"C:\BloodspirePlaytestArena"
    league_dir = r"C:\BPClone_ClaudeProdCurrent\saves\league"

    analyzer = MetaAnalyzer(player_dir, league_dir)

    # Process all available turn directories in the league save folder
    turn_dirs = sorted([d for d in os.listdir(league_dir) if d.startswith("turn_")])
    for td in turn_dirs:
        turn_num = td.replace("turn_", "")
        analyzer.process_turn(turn_num)

    report_path = os.path.join(player_dir, "league_meta_analysis.html")
    analyzer.generate_html_report(report_path)

if __name__ == "__main__":
    main()
