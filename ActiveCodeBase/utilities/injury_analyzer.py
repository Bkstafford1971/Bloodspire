#!/usr/bin/env python3
# =============================================================================
# Injury Analyzer Utility
# =============================================================================
# Analyzes permanent injury rates and patterns for a specified turn.
# Generates markdown reports that can be exported and converted to HTML.
# =============================================================================

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import json
import os
import sys
from datetime import datetime
from collections import defaultdict

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class InjuryAnalyzer:
    """Analyzes permanent injuries across a league turn."""

    def __init__(self, parent):
        """Initialize the injury analyzer."""
        self.parent = parent
        self.window = tk.Toplevel(parent)
        self.window.title("Permanent Injury Analyzer")
        self.window.geometry("700x600")
        self.window.configure(bg="#1a1a2e")

        self.league_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "saves", "league"
        )

        self.setup_ui()

    def setup_ui(self):
        """Set up the analyzer UI."""

        # Header
        header = tk.Frame(self.window, bg="#16213e", height=60)
        header.pack(fill=tk.X, padx=0, pady=0)
        header.pack_propagate(False)

        title = tk.Label(
            header,
            text="Permanent Injury Analyzer",
            font=("Arial", 14, "bold"),
            bg="#16213e",
            fg="#e94560"
        )
        title.pack(pady=8)

        # Content frame
        content = tk.Frame(self.window, bg="#1a1a2e")
        content.pack(fill=tk.BOTH, expand=True, padx=20, pady=20)

        # Turn selection
        selection_frame = tk.Frame(content, bg="#1a1a2e")
        selection_frame.pack(fill=tk.X, pady=(0, 15))

        tk.Label(
            selection_frame,
            text="Select Turn:",
            font=("Arial", 11, "bold"),
            bg="#1a1a2e",
            fg="#ffffff"
        ).pack(side=tk.LEFT, padx=(0, 10))

        self.turn_var = tk.StringVar()
        self.turn_spinbox = ttk.Spinbox(
            selection_frame,
            from_=1,
            to=100,
            textvariable=self.turn_var,
            width=10,
            font=("Arial", 11)
        )
        self.turn_spinbox.pack(side=tk.LEFT, padx=5)
        self.turn_spinbox.set("22")  # Default to turn 22

        # Analysis options
        options_frame = tk.LabelFrame(
            content,
            text="Analysis Options",
            bg="#2d2d44",
            fg="#e94560",
            font=("Arial", 10, "bold"),
            padx=10,
            pady=10
        )
        options_frame.pack(fill=tk.X, pady=(0, 15))

        self.include_list_var = tk.BooleanVar(value=True)
        check1 = tk.Checkbutton(
            options_frame,
            text="Include injured warriors list",
            variable=self.include_list_var,
            bg="#2d2d44",
            fg="#ffffff",
            selectcolor="#16213e",
            activebackground="#2d2d44",
            activeforeground="#e94560",
            cursor="hand2"
        )
        check1.pack(anchor="w", pady=3)

        self.include_analysis_var = tk.BooleanVar(value=True)
        check2 = tk.Checkbutton(
            options_frame,
            text="Include analysis and insights",
            variable=self.include_analysis_var,
            bg="#2d2d44",
            fg="#ffffff",
            selectcolor="#16213e",
            activebackground="#2d2d44",
            activeforeground="#e94560",
            cursor="hand2"
        )
        check2.pack(anchor="w", pady=3)

        # Status frame
        status_frame = tk.Frame(content, bg="#1a1a2e")
        status_frame.pack(fill=tk.X, pady=(0, 15))

        self.status_label = tk.Label(
            status_frame,
            text="Ready to analyze",
            font=("Arial", 10),
            bg="#1a1a2e",
            fg="#cccccc"
        )
        self.status_label.pack(anchor="w")

        # Buttons frame
        buttons_frame = tk.Frame(content, bg="#1a1a2e")
        buttons_frame.pack(fill=tk.X, pady=(0, 10))

        analyze_btn = tk.Button(
            buttons_frame,
            text="Generate Report",
            font=("Arial", 11, "bold"),
            bg="#e94560",
            fg="#ffffff",
            activebackground="#ff6b7a",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            cursor="hand2",
            command=self.generate_report,
            padx=20,
            pady=8
        )
        analyze_btn.pack(side=tk.LEFT, padx=(0, 10))

        export_btn = tk.Button(
            buttons_frame,
            text="Export Report",
            font=("Arial", 11, "bold"),
            bg="#16213e",
            fg="#e94560",
            activebackground="#1a1a2e",
            activeforeground="#ff6b7a",
            relief=tk.FLAT,
            cursor="hand2",
            command=self.export_report,
            padx=20,
            pady=8
        )
        export_btn.pack(side=tk.LEFT, padx=5)

        close_btn = tk.Button(
            buttons_frame,
            text="Close",
            font=("Arial", 11),
            bg="#2d2d44",
            fg="#cccccc",
            activebackground="#16213e",
            activeforeground="#cccccc",
            relief=tk.FLAT,
            cursor="hand2",
            command=self.window.destroy,
            padx=20,
            pady=8
        )
        close_btn.pack(side=tk.RIGHT)

        # Output area
        output_label = tk.Label(
            content,
            text="Report Preview:",
            font=("Arial", 10, "bold"),
            bg="#1a1a2e",
            fg="#ffffff"
        )
        output_label.pack(anchor="w", pady=(15, 5))

        # Text widget with scrollbar
        text_frame = tk.Frame(content, bg="#2d2d44")
        text_frame.pack(fill=tk.BOTH, expand=True)

        scrollbar = ttk.Scrollbar(text_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.output_text = tk.Text(
            text_frame,
            wrap=tk.WORD,
            bg="#1a1a2e",
            fg="#cccccc",
            font=("Courier", 9),
            yscrollcommand=scrollbar.set
        )
        self.output_text.pack(fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.output_text.yview)

        self.report_data = None

    def get_available_turns(self):
        """Get list of available turn directories."""
        turns = []
        if os.path.exists(self.league_dir):
            for item in os.listdir(self.league_dir):
                if item.startswith("turn_"):
                    try:
                        turn_num = int(item.split("_")[1])
                        turns.append(turn_num)
                    except (ValueError, IndexError):
                        pass
        return sorted(turns)

    def generate_report(self):
        """Generate the injury report for the selected turn."""
        try:
            turn_num = int(self.turn_var.get())
            self.status_label.config(text=f"Analyzing Turn {turn_num}...", fg="#ffaa00")
            self.window.update()

            turn_dir = os.path.join(self.league_dir, f"turn_{turn_num:04d}")
            if not os.path.exists(turn_dir):
                messagebox.showerror("Error", f"Turn {turn_num} directory not found.")
                self.status_label.config(text="Ready to analyze", fg="#cccccc")
                return

            # Analyze injuries
            self.report_data = self.analyze_turn(turn_dir, turn_num)

            # Generate markdown
            markdown = self.generate_markdown(self.report_data, turn_num)

            # Display in text widget
            self.output_text.config(state=tk.NORMAL)
            self.output_text.delete(1.0, tk.END)
            self.output_text.insert(1.0, markdown)
            self.output_text.config(state=tk.DISABLED)

            self.status_label.config(
                text=f"Report generated for Turn {turn_num} - {len(self.report_data['injured_warriors'])} warriors injured",
                fg="#00aa00"
            )

        except ValueError:
            messagebox.showerror("Error", "Please enter a valid turn number.")
            self.status_label.config(text="Ready to analyze", fg="#cccccc")

    def analyze_turn(self, turn_dir, turn_num):
        """Analyze injuries for a specific turn by parsing fight narratives."""
        injured_warriors = {}
        total_warriors = set()
        injury_locations = defaultdict(int)
        warrior_info_cache = {}  # Cache warrior info from bouts

        # Scan all result files
        for filename in os.listdir(turn_dir):
            if filename.startswith("result_") and filename.endswith(".json"):
                filepath = os.path.join(turn_dir, filename)
                try:
                    with open(filepath, 'r') as f:
                        fight_data = json.load(f)

                    # Extract team data
                    team_name = fight_data.get("team_name", "Unknown")
                    manager_name = fight_data.get("manager_name", "Unknown")

                    # Cache warrior info from bouts
                    bouts = fight_data.get("bouts", [])
                    for bout in bouts:
                        warrior_name = bout.get("warrior_name", "Unknown")
                        opponent_name = bout.get("opponent_name", "Unknown")
                        result = bout.get("result", "UNKNOWN")

                        total_warriors.add(warrior_name)
                        total_warriors.add(opponent_name)

                        # Cache warrior info
                        if warrior_name not in warrior_info_cache:
                            warrior_info_cache[warrior_name] = {
                                "team": team_name,
                                "manager": manager_name,
                                "record": f"{bout.get('wins', 0)}-{bout.get('losses', 0)}-{bout.get('kills', 0)}",
                                "result": result
                            }

                        if opponent_name not in warrior_info_cache:
                            opponent_team = bout.get("opponent_team", "Unknown")
                            opponent_manager = bout.get("opponent_manager", "Unknown")
                            warrior_info_cache[opponent_name] = {
                                "team": opponent_team,
                                "manager": opponent_manager,
                                "record": f"{bout.get('opponent_wins', 0)}-{bout.get('opponent_losses', 0)}-{bout.get('opponent_kills', 0)}",
                                "result": "WIN" if result == "LOSS" else "LOSS"
                            }

                    # Parse fight narratives for injuries
                    fight_logs = fight_data.get("fight_logs", {})
                    for fight_id, narrative in fight_logs.items():
                        if isinstance(narrative, str):
                            injuries_found = self.extract_injuries_from_narrative(narrative)
                            for warrior_name, locations in injuries_found.items():
                                if warrior_name and warrior_name != "Unknown":
                                    total_warriors.add(warrior_name)
                                    if warrior_name not in injured_warriors:
                                        info = warrior_info_cache.get(warrior_name, {
                                            "team": "Unknown",
                                            "manager": "Unknown",
                                            "record": "0-0-0",
                                            "result": "Unknown"
                                        })
                                        injured_warriors[warrior_name] = {
                                            "team": info.get("team", "Unknown"),
                                            "manager": info.get("manager", "Unknown"),
                                            "record": info.get("record", "0-0-0"),
                                            "result": info.get("result", "Unknown"),
                                            "locations": []
                                        }
                                    # Add locations
                                    for location in locations:
                                        if location not in injured_warriors[warrior_name]["locations"]:
                                            injured_warriors[warrior_name]["locations"].append(location)
                                            injury_locations[location] += 1

                except (json.JSONDecodeError, KeyError) as e:
                    pass

        # Calculate statistics
        total_injured = len(injured_warriors)
        total_warriors_count = len(total_warriors)
        injury_percentage = (total_injured / total_warriors_count * 100) if total_warriors_count > 0 else 0

        # Count injury frequencies
        one_injury = sum(1 for w in injured_warriors.values() if len(w["locations"]) == 1)
        two_injuries = sum(1 for w in injured_warriors.values() if len(w["locations"]) == 2)
        three_plus_injuries = sum(1 for w in injured_warriors.values() if len(w["locations"]) >= 3)

        return {
            "turn": turn_num,
            "total_warriors": total_warriors_count,
            "total_injured": total_injured,
            "injury_percentage": injury_percentage,
            "one_injury": one_injury,
            "two_injuries": two_injuries,
            "three_plus_injuries": three_plus_injuries,
            "injury_locations": dict(injury_locations),
            "injured_warriors": injured_warriors,
        }

    def extract_injuries_from_narrative(self, narrative):
        """Extract injuries from fight narrative text marked with ***."""
        injuries_found = {}

        # Look for *** markers
        import re
        pattern = r'\*\*\*(.*?)\*\*\*'
        matches = re.findall(pattern, narrative)

        for match in matches:
            match_lower = match.lower()
            # Look for injury-related text
            if "injury" in match_lower or "perm" in match_lower or "wound" in match_lower:
                # Extract warrior name and location
                parts = match.split()
                if len(parts) >= 2:
                    # Usually format is "WARRIOR_NAME ... LOCATION injury"
                    warrior_name = None
                    location = None

                    # Find the warrior name (usually first capitalized word)
                    for part in parts:
                        if part.isupper() and part not in ["INJURY", "PERM", "PERMANENT"]:
                            warrior_name = part
                            break

                    # Extract location
                    location = self.extract_location_from_text(match)

                    if warrior_name and location:
                        if warrior_name not in injuries_found:
                            injuries_found[warrior_name] = []
                        if location not in injuries_found[warrior_name]:
                            injuries_found[warrior_name].append(location)

        return injuries_found

    def extract_location_from_text(self, text):
        """Extract injury location from text."""
        text_lower = text.lower()
        locations = [
            "head", "chest", "abdomen", "primary arm", "secondary arm",
            "primary leg", "secondary leg", "weapon arm", "shield arm"
        ]
        for location in locations:
            if location in text_lower:
                return location
        return None

    def generate_markdown(self, data, turn_num):
        """Generate markdown report from analyzed data."""
        markdown = f"""# TURN {turn_num} PERMANENT INJURIES ANALYSIS REPORT

## SUMMARY STATISTICS

| Metric | Value |
|--------|-------|
| **Total Warriors Injured** | {data['total_injured']} |
| **Warriors with 1 Injury** | {data['one_injury']} |
| **Warriors with 2 Injuries** | {data['two_injuries']} |
| **Warriors with 3+ Injuries** | {data['three_plus_injuries']} |
| **Total Warriors in Arena** | {data['total_warriors']} |
| **Percentage Injured** | **{data['injury_percentage']:.1f}%** |

---

"""

        # Injured warriors list
        if self.include_list_var.get() and data['injured_warriors']:
            markdown += "## INJURED WARRIORS - DETAILED LIST\n\n"
            markdown += "| Warrior Name | Team Name | Manager Name | Record | Turn Result | Injury Location(s) |\n"
            markdown += "|---|---|---|---|---|---|\n"

            for warrior_name in sorted(data['injured_warriors'].keys()):
                w = data['injured_warriors'][warrior_name]
                locations = ", ".join(w['locations'])
                markdown += f"| {warrior_name} | {w['team']} | {w['manager']} | {w['record']} | {w['result']} | {locations} |\n"

            markdown += "\n---\n\n"

        # Injury location distribution
        if data['injury_locations']:
            markdown += "## INJURY LOCATION DISTRIBUTION\n\n"
            markdown += "| Location | Count |\n"
            markdown += "|----------|-------|\n"
            total_injuries = sum(data['injury_locations'].values())
            for location in sorted(data['injury_locations'].keys()):
                count = data['injury_locations'][location]
                percentage = (count / total_injuries * 100) if total_injuries > 0 else 0
                markdown += f"| {location} | {count} ({percentage:.1f}%) |\n"
            markdown += f"| **TOTAL** | **{total_injuries}** |\n\n"

        # Analysis
        if self.include_analysis_var.get():
            markdown += "## ANALYSIS\n\n"
            markdown += f"Turn {turn_num} had **{data['injury_percentage']:.1f}%** of warriors sustain permanent injuries "
            markdown += f"({data['total_injured']} out of {data['total_warriors']} warriors).\n\n"

            if data['three_plus_injuries'] > 0:
                markdown += f"**Notable:** {data['three_plus_injuries']} warrior(s) sustained 3 or more injuries this turn.\n\n"

            markdown += "---\n\n"

        markdown += f"*Report Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*\n"
        markdown += f"*Data Source: Turn {turn_num} Fight Results*\n"

        return markdown

    def export_report(self):
        """Export the current report to a markdown file."""
        if self.report_data is None:
            messagebox.showwarning("Warning", "Please generate a report first.")
            return

        filename = filedialog.asksaveasfilename(
            defaultextension=".md",
            filetypes=[("Markdown files", "*.md"), ("All files", "*.*")],
            initialfile=f"TURN_{self.report_data['turn']:02d}_INJURY_REPORT.md"
        )

        if filename:
            try:
                markdown = self.output_text.get(1.0, tk.END)
                with open(filename, 'w') as f:
                    f.write(markdown)
                messagebox.showinfo("Success", f"Report exported to:\n{filename}")
                self.status_label.config(text=f"Report exported to {os.path.basename(filename)}", fg="#00aa00")
            except IOError as e:
                messagebox.showerror("Error", f"Failed to export report:\n{str(e)}")
                self.status_label.config(text="Export failed", fg="#ff0000")
