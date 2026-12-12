#!/usr/bin/env python3
"""
Warrior Strategic Sandbox Web Application
Flask-based UI for analyzing warrior blueprints and validating them via A/B simulations.
"""

import os
import sys
from flask import Flask, render_template_string, request, jsonify

# Setup paths
GAME_DIR = r"C:\BPClone_ClaudeProdCurrent"
PLAYER_DIR = r"C:\BloodspirePlaytestArena"
LEAGUE_DIR = r"C:\BPClone_ClaudeProdCurrent\saves\league"

sys.path.insert(0, GAME_DIR)
os.chdir(GAME_DIR)

from warrior_analyzer import WarriorLoader, BlueprintEngine, CombatHeuristics
from warrior_sandbox import WarriorSandbox

app = Flask(__name__)

# Initialize Sandbox and Loader
loader = WarriorLoader(PLAYER_DIR)
sandbox = WarriorSandbox(PLAYER_DIR, LEAGUE_DIR)
heuristics = CombatHeuristics()

# Mapping to keep track of which warrior belongs to which team
warrior_to_team = {}

def refresh_warrior_mapping():
    """Scan team files to map warrior names to their team IDs."""
    global warrior_to_team
    warrior_to_team = {}
    teams_dir = os.path.join(PLAYER_DIR, "teams")
    if not os.path.exists(teams_dir):
        return

    team_files = [f for f in os.listdir(teams_dir) if f.startswith("team_") and f.endswith(".json")]
    for tf in team_files:
        try:
            with open(os.path.join(teams_dir, tf), 'r', encoding='utf-8') as f:
                import json
                data = json.load(f)
                team_id = data.get("team_id")
                if team_id is None:
                    continue
                warriors = data.get("warriors", [])
                for w in warriors:
                    if not w.get("is_dead", False) and not w.get("is_retired", False):
                        warrior_to_team[w["name"]] = team_id
        except Exception as e:
            print(f"Error mapping team file {tf}: {e}")

# Initial mapping
refresh_warrior_mapping()

HTML_TEMPLATE = '''
<!DOCTYPE html>
<html>
<head>
    <title>Warrior Strategic Sandbox</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: #f0f2f5; color: #333; }
        .container { max-width: 1100px; margin: 0 auto; padding: 30px; }
        header { background: #1a2a3a; color: white; padding: 25px; margin-bottom: 30px; border-radius: 8px; box-shadow: 0 4px 6px rgba(0,0,0,0.1); }
        h1 { font-size: 26px; margin-bottom: 5px; }
        .subtitle { font-size: 14px; opacity: 0.8; }

        .card { background: white; padding: 25px; margin-bottom: 25px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.05); }
        .card h2 { font-size: 20px; margin-bottom: 20px; color: #1a2a3a; border-bottom: 2px solid #eee; padding-bottom: 10px; }

        .controls { display: flex; gap: 15px; align-items: center; }
        select { padding: 10px 15px; border: 1px solid #ccc; border-radius: 5px; font-size: 15px; min-width: 250px; }
        button { background: #2c5282; color: white; border: none; padding: 10px 20px; border-radius: 5px; cursor: pointer; font-size: 15px; transition: background 0.2s; }
        button:hover { background: #2a4365; }
        button:disabled { background: #a0aec0; cursor: not-allowed; }

        .blueprint-table { width: 100%; border-collapse: collapse; margin-top: 15px; }
        .blueprint-table th, .blueprint-table td { padding: 12px; text-align: left; border-bottom: 1px solid #eee; }
        .blueprint-table th { background: #f8fafc; color: #64748b; font-size: 13px; text-transform: uppercase; }
        .blueprint-table td { font-size: 15px; }
        .rec-value { font-weight: bold; color: #2c5282; }

        .results-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-top: 20px; }
        .result-box { padding: 20px; border-radius: 8px; text-align: center; }
        .result-box h3 { font-size: 14px; color: #666; margin-bottom: 10px; text-transform: uppercase; }
        .result-box .value { font-size: 32px; font-weight: bold; }
        .result-box .delta { font-size: 24px; font-weight: bold; margin-top: 5px; }

        .verdict-banner { padding: 20px; border-radius: 8px; text-align: center; margin-bottom: 20px; font-size: 20px; font-weight: bold; }
        .verdict-HIGH-IMPACT { background: #c6f6d5; color: #22543d; border: 2px solid #48bb78; }
        .verdict-MODEST-GAIN { background: #ebf8ff; color: #2a4365; border: 2px solid #4299e1; }
        .verdict-NEUTRAL { background: #edf2f7; color: #4a5568; border: 2px solid #cbd5e0; }
        .verdict-REGRESSION { background: #fff5f5; color: #822727; border: 2px solid #f56565; }

        .loading { display: none; text-align: center; padding: 40px; }
        .spinner { border: 4px solid #f3f3f3; border-top: 4px solid #2c5282; border-radius: 50%; width: 40px; height: 40px; animation: spin 1s linear infinite; margin: 0 auto 15px; }
        @keyframes spin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }

        .hidden { display: none; }
        .error-msg { background: #fff5f5; color: #c53030; padding: 15px; border-radius: 5px; margin-bottom: 20px; border: 1px solid #feb2b2; display: none; }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>⚔️ Warrior Strategic Sandbox</h1>
            <p class="subtitle">Empirical Blueprint Validation via Combat Simulations</p>
        </header>

        <div id="error" class="error-msg"></div>

        <div class="card" style="background: #f8fafc; border-left: 5px solid #2c5282;">
            <h2 style="border: none; margin-bottom: 10px;">📖 How to Read This Analysis</h2>
            <div style="font-size: 14px; line-height: 1.6; color: #4a5568;">
                <p style="margin-bottom: 10px;">The Sandbox compares your <strong>Baseline</strong> (how you are currently fighting) against a <strong>Blueprint</strong> (an idealized strategy based on your warrior's stats, race, and archetype).</p>
                <ul style="margin-left: 20px; margin-bottom: 10px;">
                    <li><strong>Identity:</strong> The archetype (e.g., "Precision Sniper") that best matches your stats. The blueprint is built for this role.</li>
                    <li><strong>Win Rate Delta:</strong> The percentage difference in wins. A <strong>+10%</strong> delta means the blueprint won 10% more fights than your current setup.</li>
                    <li><strong>Verdict:</strong>
                        <br>🚀 <strong>High Impact:</strong> The theory is correct. Applying the blueprint will significantly improve your results.
                        <br>📈 <strong>Modest Gain:</strong> The blueprint provides a slight edge.
                        <br>⚖️ <strong>Neutral:</strong> No significant difference. Your current setup is just as good.
                        <br>⚠️ <strong>Regression:</strong> The blueprint performed <em>worse</em>. This happens when your current strategies are already perfectly countering your specific opponents. <strong>Do not change your strategies in this case!</strong>
                    </li>
                </ul>
            </div>
        </div>

        <div class="card">
            <h2>🎯 Target Warrior</h2>
            <div class="controls">
                <select id="warriorSelect">
                    <option value="">-- Select a Warrior --</option>
                </select>
                <button id="analyzeBtn" onclick="analyzeWarrior()">Analyze & Blueprint</button>
            </div>
        </div>

        <div id="blueprintSection" class="card hidden">
            <h2>📋 Recommended Blueprint</h2>
            <p id="identityDisplay" style="margin-bottom: 15px; font-style: italic; color: #666;"></p>
            <table class="blueprint-table">
                <thead>
                    <tr>
                        <th>Trigger</th>
                        <th>Recommended Style</th>
                        <th>Recommended Activity</th>
                    </tr>
                </thead>
                <tbody id="blueprintBody"></tbody>
            </table>
            <div style="margin-top: 25px; text-align: right;">
                <button id="simBtn" onclick="runSimulation()">🚀 Run A/B Simulations</button>
            </div>
        </div>

        <div id="loading" class="loading">
            <div class="spinner"></div>
            <p>Running A/B Simulations... (Running 10 fights per opponent)</p>
        </div>

        <div id="resultsSection" class="card hidden">
            <h2>📊 Simulation Results</h2>
            <div id="verdictBanner" class="verdict-banner"></div>

            <div class="results-grid">
                <div class="result-box" style="background: #f8fafc; border: 1px solid #e2e8f0;">
                    <h3>Baseline Win Rate</h3>
                    <div id="baselineWr" class="value">0%</div>
                </div>
                <div class="result-box" style="background: #f0f9ff; border: 1px solid #bae6fd;">
                    <h3>Blueprint Win Rate</h3>
                    <div id="blueprintWr" class="value">0%</div>
                    <div id="winDelta" class="delta">0%</div>
                </div>
            </div>

            <div style="margin-top: 25px;">
                <h3>Matchup Breakdown</h3>
                <table class="blueprint-table">
                    <thead>
                        <tr>
                            <th>Opponent</th>
                            <th>Baseline WR</th>
                            <th>Blueprint WR</th>
                            <th>Delta</th>
                        </tr>
                    </thead>
                    <tbody id="breakdownBody"></tbody>
                </table>
            </div>
        </div>
    </div>

    <script>
        async function loadWarriors() {
            try {
                const resp = await fetch('/api/warriors');
                const data = await resp.json();
                const select = document.getElementById('warriorSelect');
                data.warriors.forEach(name => {
                    const opt = document.createElement('option');
                    opt.value = name;
                    opt.textContent = name;
                    select.appendChild(opt);
                });
            } catch (e) {
                showError("Failed to load warriors: " + e.message);
            }
        }

        async function analyzeWarrior() {
            const name = document.getElementById('warriorSelect').value;
            if (!name) return;

            hideAll();
            try {
                const resp = await fetch(`/api/analyze?name=${encodeURIComponent(name)}`);
                const data = await resp.json();

                if (data.error) throw new Error(data.error);

                document.getElementById('identityDisplay').textContent = `Detected Identity: ${data.identity}`;
                const body = document.getElementById('blueprintBody');
                body.innerHTML = '';

                const canonicalOrder = ["Very Tired", "Heavy Damage", "Medium Damage", "Default Loop"];
                canonicalOrder.forEach(trigger => {
                    const val = data.blueprint[trigger];
                    if (!val) return;

                    const row = `<tr>
                        <td>${trigger}</td>
                        <td class="rec-value">${val[0]}</td>
                        <td class="rec-value">${val[1]}</td>
                    </tr>`;
                    body.innerHTML += row;
                });

                document.getElementById('blueprintSection').classList.remove('hidden');
            } catch (e) {
                showError(e.message);
            }
        }

        async function runSimulation() {
            const name = document.getElementById('warriorSelect').value;
            if (!name) return;

            document.getElementById('blueprintSection').classList.add('hidden');
            document.getElementById('resultsSection').classList.add('hidden');
            document.getElementById('loading').style.display = 'block';
            document.getElementById('error').style.display = 'none';

            try {
                const resp = await fetch(`/api/simulate?name=${encodeURIComponent(name)}`);
                const data = await resp.json();

                if (data.error) throw new Error(data.error);

                // Verdict Banner
                const banner = document.getElementById('verdictBanner');
                const finalDelta = data.final_delta;
                banner.textContent = `Verdict: ${data.verdict} (Delta: ${finalDelta >= 0 ? '+' : ''}${finalDelta.toFixed(2)}%)`;
                banner.className = 'verdict-banner verdict-' + data.verdict.replace(' ', '-');

                document.getElementById('baselineWr').textContent = data.final_baseline_wr.toFixed(2) + '%';
                document.getElementById('blueprintWr').textContent = data.final_blueprint_wr.toFixed(2) + '%';

                const deltaEl = document.getElementById('winDelta');
                deltaEl.textContent = (finalDelta >= 0 ? '+' : '') + finalDelta.toFixed(2) + '%';
                deltaEl.style.color = finalDelta >= 0 ? '#2f855a' : '#c53030';

                const body = document.getElementById('breakdownBody');
                body.innerHTML = '';
                data.results.forEach(res => {
                    const row = `<tr>
                        <td>${res.opponent}</td>
                        <td>${res.baseline.toFixed(1)}%</td>
                        <td>${res.blueprint.toFixed(1)}%</td>
                        <td style="color: ${res.delta >= 0 ? '#2f855a' : '#c53030'}">${res.delta >= 0 ? '+' : ''}${res.delta.toFixed(1)}%</td>
                    </tr>`;
                    body.innerHTML += row;
                });

                document.getElementById('resultsSection').classList.remove('hidden');
            } catch (e) {
                showError(e.message);
            } finally {
                document.getElementById('loading').style.display = 'none';
            }
        }

        function showError(msg) {
            const el = document.getElementById('error');
            el.textContent = msg;
            el.style.display = 'block';
        }

        function hideAll() {
            document.getElementById('blueprintSection').classList.add('hidden');
            document.getElementById('resultsSection').classList.add('hidden');
            document.getElementById('error').style.display = 'none';
        }

        window.addEventListener('DOMContentLoaded', loadWarriors);
    </script>
</body>
</html>
'''

@app.route('/')
def index():
    return render_template_string(HTML_TEMPLATE)

@app.route('/api/warriors')
def api_get_warriors():
    print("DEBUG: /api/warriors called")
    warriors = loader.load_all_warriors()
    print(f"DEBUG: Found {len(warriors)} warriors")
    return jsonify({'warriors': [w.name for w in warriors]})

@app.route('/api/analyze')
def api_analyze():
    name = request.args.get('name')
    if not name:
        return jsonify({'error': 'No warrior name provided'}), 400

    try:
        all_warriors = loader.load_all_warriors()
        target = next((w for w in all_warriors if w.name == name), None)
        if not target:
            return jsonify({'error': 'Warrior not found'}), 404

        findings, identity_data = heuristics.analyze(target)
        identity = identity_data.get("identity", "Standard Combatant")
        blueprint = BlueprintEngine.get_recommended_blueprint(target, identity, findings)

        return jsonify({
            'name': name,
            'identity': identity,
            'blueprint': blueprint
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/simulate')
def api_simulate():
    name = request.args.get('name')
    if not name:
        return jsonify({'error': 'No warrior name provided'}), 400

    try:
        # Refresh mapping to ensure we have the latest team associations
        refresh_warrior_mapping()
        team_id = warrior_to_team.get(name)
        if team_id is None:
            return jsonify({'error': f"Could not find team ID for warrior {name}"}), 404

        # Run the AB test from WarriorSandbox
        results = sandbox.run_ab_test(warrior_name=name, team_id=team_id)

        # Format delta for JS (handle the :+.2f logic in JS, but we can send raw float)
        return jsonify(results)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    print("=" * 80)
    print("Warrior Strategic Sandbox - Web UI")
    print("=" * 80)
    print("\nStarting Flask server...")
    print("Open your browser to: http://localhost:5000")
    print("\nPress Ctrl+C to stop the server\n")

    app.run(debug=True, port=5000, use_reloader=False)
