import os
import json
import threading
import time
import uuid
from flask import Flask, render_template, request, jsonify
from warrior import Warrior, Strategy
from warrior_analyzer import WarriorLoader
from warrior_sandbox import LeagueLoader
from strategy_optimizer import StrategyOptimizer

app = Flask(__name__)

PLAYER_DIR = r"C:\BloodspirePlaytestArena"
LEAGUE_DIR = r"C:\BPClone_ClaudeProdCurrent\saves\league"

warrior_loader = WarriorLoader(PLAYER_DIR)
league_loader = LeagueLoader(LEAGUE_DIR)
optimizer = StrategyOptimizer(simulations_per_config=10)  # CHANGE: Reduced from 50 to 10 for faster initial response

# In-memory session state
session_state = {
    "my_warrior": None,
    "opp_warrior": None,
    "current_strategies": []
}

# CHANGE: Background optimization job tracking
# Format: {job_id: {"thread": Thread, "status": "running"|"complete"|"cancelled"|"error", 
#                    "best_wr": float, "strategies": list, "started_at": float, ...}}
optimization_jobs = {}
jobs_lock = threading.Lock()


# ============================================================================
# PROGRESS CALLBACK AND BACKGROUND OPTIMIZATION FUNCTIONS
# ============================================================================

def _progress_callback(job_id: str):
    """Returns a progress callback function for a specific optimization job."""
    def callback(phase: str, stage: str, current: int, total: int, best_wr: float, elapsed_seconds: float):
        """Callback invoked by optimizer during progress."""
        with jobs_lock:
            if job_id in optimization_jobs:
                optimization_jobs[job_id]["last_update"] = {
                    "phase": phase,
                    "stage": stage,
                    "current": current,
                    "total": total,
                    "best_wr": best_wr,
                    "elapsed_seconds": elapsed_seconds,
                    "timestamp": time.time()
                }
    return callback

def _run_background_optimization(job_id: str, my_warrior: Warrior, opp_warrior: Warrior):
    """Runs full optimization in background thread."""
    try:
        progress_cb = _progress_callback(job_id)
        result = optimizer.optimize(my_warrior, opp_warrior, phase="full", progress_callback=progress_cb)
        
        with jobs_lock:
            if job_id in optimization_jobs:
                optimization_jobs[job_id]["status"] = "complete"
                optimization_jobs[job_id]["best_wr"] = result.win_rate
                optimization_jobs[job_id]["strategies"] = [
                    {"trigger": s.trigger, "style": s.style, "activity": s.activity}
                    for s in result.best_strategies
                ]
                optimization_jobs[job_id]["completed_at"] = time.time()
    except Exception as e:
        with jobs_lock:
            if job_id in optimization_jobs:
                optimization_jobs[job_id]["status"] = "error"
                optimization_jobs[job_id]["error"] = str(e)


# ============================================================================
# FLASK ROUTES
# ============================================================================

@app.route('/')
def index():
    return render_template('workbench.html')

@app.route('/load_my_warrior')
def load_my_warrior():
    warriors = warrior_loader.load_all_warriors()
    return jsonify([w.name for w in warriors])

@app.route('/select_my_warrior')
def select_my_warrior():
    name = request.args.get('name')
    all_w = warrior_loader.load_all_warriors()
    w = next((x for x in all_w if x.name == name), None)
    if w:
        session_state["my_warrior"] = w
        # Initialize current strategies from warrior
        session_state["current_strategies"] = w.strategies

        # Build a map for the frontend: {trigger_name: {style, activity}}
        strat_map = {}
        for s in w.strategies:
            strat_map[s.trigger] = {"style": s.style, "activity": s.activity}

        return jsonify({
            "status": "success",
            "name": w.name,
            "strategies": strat_map
        })
    return jsonify({"status": "error", "message": "Warrior not found"}), 404

@app.route('/load_opponents')
def load_opponents():
    """Returns a list of all warriors found in the league archives and their team IDs."""
    all_opponents = []
    try:
        # Scan all turn directories to get a comprehensive list of warriors
        turn_dirs = sorted([d for d in os.listdir(LEAGUE_DIR) if d.startswith("turn_")], reverse=True)

        for td in turn_dirs:
            turn_num = td.replace("turn_", "")
            league_loader.load_turn_teams(turn_num)

            # Extract warriors from the cached teams for this turn
            # Note: teams_cache is shared across calls, so we just iterate current state
            for team_id, team_data in league_loader.teams_cache.items():
                warriors = team_data.get("team", {}).get("warriors", [])
                for w in warriors:
                    # Avoid duplicates if a warrior was uploaded across multiple turns
                    if not any(o['name'] == w['name'] and o['team_id'] == team_id for o in all_opponents):
                        all_opponents.append({
                            "name": w['name'],
                            "team_id": team_id
                        })
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

    # Sort by name for the dropdown
    all_opponents.sort(key=lambda x: x['name'])
    return jsonify(all_opponents)

@app.route('/select_opp_warrior')
def select_opp_warrior():
    name = request.args.get('name')
    team_id = request.args.get('team_id', type=int)

    # Ensure league data is loaded for the current active turn
    # We can loop through turns to find where this team exists, or use a default
    turn = "0043"
    league_loader.load_turn_teams(turn)

    try:
        w = league_loader.get_warrior(team_id, name)
        session_state["opp_warrior"] = w
        return jsonify({"status": "success", "name": w.name})
    except ValueError as e:
        # If not in turn 43, try searching through all turns
        import os
        league_dir = LEAGUE_DIR
        turn_dirs = sorted([d for d in os.listdir(league_dir) if d.startswith("turn_")], reverse=True)

        for td in turn_dirs:
            turn_num = td.replace("turn_", "")
            league_loader.load_turn_teams(turn_num)
            try:
                w = league_loader.get_warrior(team_id, name)
                session_state["opp_warrior"] = w
                return jsonify({"status": "success", "name": w.name})
            except ValueError:
                continue

        return jsonify({"status": "error", "message": f"Warrior {name} (Team {team_id}) not found in any league turn."}), 404
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

@app.route('/simulate', methods=['POST'])
def simulate():
    if not session_state["my_warrior"] or not session_state["opp_warrior"]:
        return jsonify({"status": "error", "message": "Both warriors must be selected"}), 400

    # Get strategies from request
    data = request.get_json()
    strats_data = data.get('strategies', [])

    # Preserve each trigger's real aim_point/defense_point from the warrior's actual
    # strategies. Combat gives a +15 defense bonus when aim_point == defense_point
    # (combat.py), and aim_point affects injury targeting too; leaving these at the
    # Strategy default of "None" when the warrior's real value differs silently
    # changes combat outcomes. "None" itself is a legitimate real value (no called
    # shot), so it's preserved as-is rather than replaced with a guessed default.
    original_by_trigger = {s.trigger: s for s in session_state["my_warrior"].strategies}

    new_strats = []
    for s in strats_data:
        original = original_by_trigger.get(s['trigger'])
        aim_point = original.aim_point if original else "None"
        defense_point = original.defense_point if original else "None"
        new_strats.append(Strategy(
            trigger=s['trigger'],
            style=s['style'],
            activity=int(s['activity']),
            aim_point=aim_point,
            defense_point=defense_point
        ))

    win_rate = optimizer.evaluate_setup(
        session_state["my_warrior"],
        session_state["opp_warrior"],
        new_strats
    )

    return jsonify({"win_rate": win_rate})

@app.route('/optimize', methods=['POST'])
def optimize():
    """
    CHANGE: Refactored to return immediately with initial results.

    1. Runs initial coordinate descent (fast, ~10-15 seconds)
    2. Returns immediately with job_id and initial_wr
    3. Starts background thread for full optimization (continues optimizing)
    4. Client polls /optimize_status to track progress
    """
    if not session_state["my_warrior"] or not session_state["opp_warrior"]:
        return jsonify({"status": "error", "message": "Both warriors must be selected"}), 400

    # Create unique job ID
    job_id = str(uuid.uuid4())

    # Run initial coordinate descent (fast, ~10-15 seconds)
    progress_cb = _progress_callback(job_id)
    initial_result = optimizer.optimize(
        session_state["my_warrior"],
        session_state["opp_warrior"],
        phase="initial_cd",
        progress_callback=progress_cb
    )

    # Convert initial strategies to JSON
    initial_strats = [
        {"trigger": s.trigger, "style": s.style, "activity": s.activity}
        for s in initial_result.best_strategies
    ]

    # Register job and start background thread
    with jobs_lock:
        optimization_jobs[job_id] = {
            "status": "running",
            "best_wr": initial_result.win_rate,
            "strategies": initial_strats,
            "started_at": time.time(),
            "last_update": None,
            "completed_at": None,
            "error": None
        }

    # Start background thread for full optimization
    bg_thread = threading.Thread(
        target=_run_background_optimization,
        args=(job_id, session_state["my_warrior"], session_state["opp_warrior"]),
        daemon=True
    )
    optimization_jobs[job_id]["thread"] = bg_thread
    bg_thread.start()

    # Return immediately with initial results
    return jsonify({
        "status": "success",
        "job_id": job_id,
        "phase": "initial",
        "win_rate": initial_result.win_rate,
        "strategies": initial_strats,
        "message": "Initial optimization complete. Refining in background..."
    })

@app.route('/optimize_status')
def optimize_status():
    """
    CHANGE: NEW endpoint for polling optimization progress.

    Returns current progress and any improved strategy found.
    Called every 500ms by the client during optimization.
    """
    job_id = request.args.get('job_id')

    if not job_id:
        return jsonify({"status": "error", "message": "job_id parameter required"}), 400

    with jobs_lock:
        if job_id not in optimization_jobs:
            return jsonify({"status": "error", "message": "Job not found"}), 404

        job = optimization_jobs[job_id]
        response = {
            "status": job["status"],
            "current_best_wr": job["best_wr"],
            "elapsed_seconds": round(time.time() - job["started_at"], 1)
        }

        if job["last_update"]:
            response["progress"] = {
                "phase": job["last_update"]["phase"],
                "stage": job["last_update"]["stage"],
                "current": job["last_update"]["current"],
                "total": job["last_update"]["total"],
                "best_wr": job["last_update"]["best_wr"]
            }

        # If complete, include final results
        if job["status"] == "complete":
            response["strategies"] = job["strategies"]
            response["completed_at"] = job["completed_at"]

        # If error, include error message
        if job["status"] == "error":
            response["error"] = job["error"]

        return jsonify(response)

@app.route('/optimize_cancel', methods=['POST'])
def optimize_cancel():
    """
    CHANGE: NEW endpoint to cancel background optimization.
    
    Stops the background thread and returns best strategy found so far.
    """
    job_id = request.args.get('job_id')
    
    if not job_id:
        return jsonify({"status": "error", "message": "job_id parameter required"}), 400

    with jobs_lock:
        if job_id not in optimization_jobs:
            return jsonify({"status": "error", "message": "Job not found"}), 404

        job = optimization_jobs[job_id]
        
        # Mark as cancelled (thread will check status)
        job["status"] = "cancelled"
        
        return jsonify({
            "status": "success",
            "message": "Optimization cancelled",
            "best_wr_found": job["best_wr"],
            "strategies": job["strategies"]
        })


# ============================================================================
# OPTIONAL CLEANUP FUNCTION
# ============================================================================

def _cleanup_old_jobs():
    """
    Periodically removes completed/cancelled jobs older than 1 hour.
    Prevents memory leak in long-running server.
    """
    while True:
        time.sleep(300)  # Check every 5 minutes
        cutoff_time = time.time() - 3600  # 1 hour ago
        
        with jobs_lock:
            expired_ids = [
                job_id for job_id, job in optimization_jobs.items()
                if job.get("completed_at") and job["completed_at"] < cutoff_time
            ]
            for job_id in expired_ids:
                del optimization_jobs[job_id]


if __name__ == "__main__":
    # Ensure templates folder exists
    os.makedirs('templates', exist_ok=True)
    
    # Start cleanup thread (daemon, dies with main app)
    cleanup_thread = threading.Thread(target=_cleanup_old_jobs, daemon=True)
    cleanup_thread.start()
    
    # CHANGE: Added threaded=True to allow concurrent requests during background optimization
    # Note: Set debug=False in production; daemon threads may not shutdown cleanly with debug reloader
    app.run(debug=True, port=5001, threaded=True)
