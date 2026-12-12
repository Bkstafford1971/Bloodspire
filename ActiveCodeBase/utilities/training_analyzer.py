#!/usr/bin/env python3
# =============================================================================
# Training Analyzer Utility
# =============================================================================
# Analyzes skill and attribute training/learning for a specified turn.
# Shows per-manager and per-team breakdowns with success rates.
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


class TrainingAnalyzer:
    """Analyzes skill and attribute training across a league turn."""

    def __init__(self, parent):
        """Initialize the training analyzer."""
        self.parent = parent
        self.window = tk.Toplevel(parent)
        self.window.title("Skills & Attributes Training Analyzer")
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
            text="Skills & Attributes Training Analyzer",
            font=("Arial", 14, "bold"),
            bg="#16213e",
            fg="#e94560"
        )
        title.pack(pady=8)

        # Content frame
        content = tk.Frame(self.window, bg="#1a1a2e")
        content.pack(fill=tk.BOTH, expand=True, padx=20, pady=20)

        # Turn and Manager selection
        selection_frame = tk.Frame(content, bg="#1a1a2e")
        selection_frame.pack(fill=tk.X, pady=(0, 15))

        # Turn selection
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

        # Manager selection
        tk.Label(
            selection_frame,
            text="Manager:",
            font=("Arial", 11, "bold"),
            bg="#1a1a2e",
            fg="#ffffff"
        ).pack(side=tk.LEFT, padx=(20, 10))

        self.manager_var = tk.StringVar()
        self.manager_combo = ttk.Combobox(
            selection_frame,
            textvariable=self.manager_var,
            width=25,
            font=("Arial", 11),
            state="readonly"
        )
        self.manager_combo.pack(side=tk.LEFT, padx=5)
        self.manager_combo['values'] = ["All Managers"]  # Default option
        self.manager_combo.set("All Managers")

        # Load managers button
        load_btn = tk.Button(
            selection_frame,
            text="Load Managers",
            font=("Arial", 10),
            bg="#16213e",
            fg="#e94560",
            activebackground="#1a1a2e",
            activeforeground="#ff6b7a",
            relief=tk.FLAT,
            cursor="hand2",
            command=self.load_managers,
            padx=10,
            pady=4
        )
        load_btn.pack(side=tk.LEFT, padx=5)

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

        self.include_details_var = tk.BooleanVar(value=True)
        check1 = tk.Checkbutton(
            options_frame,
            text="Include manager/team breakdown",
            variable=self.include_details_var,
            bg="#2d2d44",
            fg="#ffffff",
            selectcolor="#16213e",
            activebackground="#2d2d44",
            activeforeground="#e94560",
            cursor="hand2"
        )
        check1.pack(anchor="w", pady=3)

        self.include_summary_var = tk.BooleanVar(value=True)
        check2 = tk.Checkbutton(
            options_frame,
            text="Include overall summary",
            variable=self.include_summary_var,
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
            fg="#e0e0e0",
            font=("Consolas", 10),
            yscrollcommand=scrollbar.set,
            relief=tk.FLAT,
            padx=5,
            pady=5
        )
        self.output_text.pack(fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.output_text.yview)

        self.report_data = None
        self.all_managers = []

    def load_managers(self):
        """Load available managers for the selected turn."""
        try:
            turn_num = int(self.turn_var.get())
            turn_dir = os.path.join(self.league_dir, f"turn_{turn_num:04d}")

            if not os.path.exists(turn_dir):
                messagebox.showerror("Error", f"Turn {turn_num} directory not found.")
                return

            # Scan for managers in result files
            managers = set()
            for filename in os.listdir(turn_dir):
                if filename.startswith("result_") and filename.endswith(".json"):
                    filepath = os.path.join(turn_dir, filename)
                    try:
                        with open(filepath, 'r') as f:
                            fight_data = json.load(f)
                        manager_name = fight_data.get("manager_name", "Unknown")
                        if manager_name and manager_name != "Unknown":
                            managers.add(manager_name)
                    except (json.JSONDecodeError, KeyError):
                        pass

            # Update combobox
            self.all_managers = sorted(list(managers))
            combo_values = ["All Managers"] + self.all_managers
            self.manager_combo['values'] = combo_values
            self.manager_combo.set("All Managers")

            self.status_label.config(
                text=f"Loaded {len(self.all_managers)} managers for Turn {turn_num}",
                fg="#00aa00"
            )

        except ValueError:
            messagebox.showerror("Error", "Please enter a valid turn number.")

    def generate_report(self):
        """Generate the training report for the selected turn and manager."""
        try:
            turn_num = int(self.turn_var.get())
            selected_manager = self.manager_var.get()

            if selected_manager == "All Managers":
                selected_manager = None
                status_text = f"Analyzing Turn {turn_num} (All Managers)..."
            else:
                status_text = f"Analyzing Turn {turn_num} ({selected_manager})..."

            self.status_label.config(text=status_text, fg="#ffaa00")
            self.window.update()

            turn_dir = os.path.join(self.league_dir, f"turn_{turn_num:04d}")
            if not os.path.exists(turn_dir):
                messagebox.showerror("Error", f"Turn {turn_num} directory not found.")
                self.status_label.config(text="Ready to analyze", fg="#cccccc")
                return

            # Analyze training
            self.report_data = self.analyze_turn(turn_dir, turn_num, selected_manager)

            # Generate formatted display text
            display_text = self.generate_display_text(self.report_data, turn_num, selected_manager)

            # Display in text widget
            self.output_text.config(state=tk.NORMAL)
            self.output_text.delete(1.0, tk.END)
            self.output_text.insert(1.0, display_text)
            self.output_text.config(state=tk.DISABLED)

            self.status_label.config(
                text=f"Report generated for Turn {turn_num}",
                fg="#00aa00"
            )

        except ValueError:
            messagebox.showerror("Error", "Please enter a valid turn number.")
            self.status_label.config(text="Ready to analyze", fg="#cccccc")

    def analyze_turn(self, turn_dir, turn_num, filter_manager=None):
        """Analyze training for a specific turn by team (5 warriors per team)."""
        team_data = {}  # Key: (manager_name, team_name), Value: stats
        ATTRIBUTES = {"strength", "dexterity", "constitution", "intelligence", "presence"}

        # Scan all result files
        for filename in os.listdir(turn_dir):
            if filename.startswith("result_") and filename.endswith(".json"):
                filepath = os.path.join(turn_dir, filename)
                try:
                    with open(filepath, 'r') as f:
                        fight_data = json.load(f)

                    team_name = fight_data.get("team_name", "Unknown")
                    manager_name = fight_data.get("manager_name", "Unknown")

                    # Skip if filtering by manager and this isn't the selected manager
                    if filter_manager and manager_name != filter_manager:
                        continue

                    # Create unique key for this team
                    team_key = (manager_name, team_name)

                    # Initialize team data if not seen before
                    if team_key not in team_data:
                        team_data[team_key] = {
                            "team_name": team_name,
                            "manager_name": manager_name,
                            "warriors": [],
                            "skills_attempted": 0,
                            "attributes_attempted": 0,
                            "skills_gained": 0,
                            "attributes_gained": 0,
                        }

                    # Process only the initial 5 warrior bouts (the team's own warriors)
                    bouts = fight_data.get("bouts", [])

                    # Only process the first 5 bouts (the team's 5 warriors)
                    for bout in bouts[:5]:
                        warrior_name = bout.get("warrior_name", "Unknown")

                        # Extract training data - only count living warriors (those with training data)
                        training = bout.get("training", [])

                        # Skip dead warriors (empty training array)
                        if not training:
                            continue

                        team_data[team_key]["warriors"].append(warrior_name)

                        # Count each training slot entry
                        for train_item in training:
                            if isinstance(train_item, str):
                                train_lower = train_item.lower()

                                # Determine if this is a skill or attribute
                                is_attribute = any(attr in train_lower for attr in ATTRIBUTES)

                                # Count this as an ATTEMPT (entered into a training slot)
                                if is_attribute:
                                    team_data[team_key]["attributes_attempted"] += 1
                                else:
                                    team_data[team_key]["skills_attempted"] += 1

                                # Count as GAINED only if successful (contains "trained:" which means level increased)
                                if "trained:" in train_lower:
                                    if is_attribute:
                                        team_data[team_key]["attributes_gained"] += 1
                                    else:
                                        team_data[team_key]["skills_gained"] += 1

                except (json.JSONDecodeError, KeyError):
                    pass

        # Calculate totals across all teams (or filtered manager's teams)
        total_warriors = sum(len(team["warriors"]) for team in team_data.values())
        total_skills_attempted = sum(d["skills_attempted"] for d in team_data.values())
        total_attributes_attempted = sum(d["attributes_attempted"] for d in team_data.values())
        total_skills_gained = sum(d["skills_gained"] for d in team_data.values())
        total_attributes_gained = sum(d["attributes_gained"] for d in team_data.values())

        # Calculate rates
        skill_rate = (total_skills_gained / total_skills_attempted * 100) if total_skills_attempted > 0 else 0
        attribute_rate = (total_attributes_gained / total_attributes_attempted * 100) if total_attributes_attempted > 0 else 0

        # Calculate averages per warrior
        avg_skills_per_warrior = total_skills_gained / total_warriors if total_warriors > 0 else 0
        avg_attributes_per_warrior = total_attributes_gained / total_warriors if total_warriors > 0 else 0

        return {
            "turn": turn_num,
            "total_warriors": total_warriors,
            "team_data": team_data,
            "total_skills_attempted": total_skills_attempted,
            "total_attributes_attempted": total_attributes_attempted,
            "total_skills_gained": total_skills_gained,
            "total_attributes_gained": total_attributes_gained,
            "skill_rate": skill_rate,
            "attribute_rate": attribute_rate,
            "avg_skills_per_warrior": avg_skills_per_warrior,
            "avg_attributes_per_warrior": avg_attributes_per_warrior,
        }

    def generate_display_text(self, data, turn_num, filter_manager=None):
        """Generate formatted text for screen display (not markdown)."""
        lines = []

        # Title
        if filter_manager and filter_manager != "All Managers":
            lines.append("=" * 80)
            lines.append(f"TURN {turn_num} SKILLS & ATTRIBUTES TRAINING ANALYSIS - {filter_manager}".center(80))
            lines.append("=" * 80)
        else:
            lines.append("=" * 80)
            lines.append("TURN {} SKILLS & ATTRIBUTES TRAINING ANALYSIS".format(turn_num).center(80))
            lines.append("=" * 80)

        lines.append("")

        # Overall Summary
        lines.append("OVERALL SUMMARY")
        lines.append("-" * 80)
        lines.append("")

        # Header row
        lines.append(f"{'Metric':<30} {'Skills':>15} {'Attributes':>15} {'Average':>15}")
        lines.append("-" * 80)

        # Data rows
        lines.append(f"{'Attempted':<30} {data['total_skills_attempted']:>15} {data['total_attributes_attempted']:>15} {'—':>15}")
        lines.append(f"{'Gained/Increased':<30} {data['total_skills_gained']:>15} {data['total_attributes_gained']:>15} {'—':>15}")
        lines.append(f"{'Success Rate':<30} {data['skill_rate']:>14.1f}% {data['attribute_rate']:>14.1f}% {'—':>15}")
        lines.append(f"{'Per Warrior':<30} {data['avg_skills_per_warrior']:>15.2f} {data['avg_attributes_per_warrior']:>15.2f} {'—':>15}")

        lines.append("-" * 80)
        lines.append(f"{'Total Warriors Analyzed':<30} {str(data['total_warriors']):>15}")
        lines.append("")

        # Team Breakdown
        if self.include_details_var.get() and data['team_data']:
            lines.append("=" * 80)
            lines.append("TEAM BREAKDOWN".center(80))
            lines.append("=" * 80)
            lines.append("")

            # Sort teams by manager name, then team name
            sorted_teams = sorted(data['team_data'].items(), key=lambda x: (x[0][0], x[0][1]))

            for idx, ((manager_name, team_name), team_stats) in enumerate(sorted_teams, 1):
                num_warriors = len(team_stats["warriors"])

                # Calculate rates
                skill_rate = (team_stats["skills_gained"] / team_stats["skills_attempted"] * 100) if team_stats["skills_attempted"] > 0 else 0
                attr_rate = (team_stats["attributes_gained"] / team_stats["attributes_attempted"] * 100) if team_stats["attributes_attempted"] > 0 else 0

                # Calculate percentages against team max
                skill_pct_vs_team = (team_stats["skills_attempted"] / 15 * 100) if 15 > 0 else 0
                attr_pct_vs_team = (team_stats["attributes_attempted"] / 15 * 100) if 15 > 0 else 0

                lines.append(f"Team {idx}: {manager_name} - {team_name}")
                lines.append("-" * 80)

                # Header row
                lines.append(f"{'Metric':<30} {'Skills':>15} {'Attributes':>15}")
                lines.append("-" * 80)

                # Data rows
                lines.append(f"{'Warriors':<30} {num_warriors:>15} {num_warriors:>15}")
                lines.append(f"{'Attempted':<30} {team_stats['skills_attempted']:>15} {team_stats['attributes_attempted']:>15}")
                lines.append(f"{'Gained/Increased':<30} {team_stats['skills_gained']:>15} {team_stats['attributes_gained']:>15}")
                lines.append(f"{'Success Rate':<30} {skill_rate:>14.1f}% {attr_rate:>14.1f}%")
                lines.append(f"{'% of Team Max':<30} {skill_pct_vs_team:>14.1f}% {attr_pct_vs_team:>14.1f}%")

                lines.append("")

        lines.append("=" * 80)
        lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}".rjust(80))
        lines.append("=" * 80)

        return "\n".join(lines)

    def generate_markdown(self, data, turn_num, filter_manager=None):
        """Generate markdown report from analyzed data."""
        if filter_manager and filter_manager != "All Managers":
            title = f"# TURN {turn_num} SKILLS & ATTRIBUTES TRAINING ANALYSIS\n*{filter_manager}*"
        else:
            title = f"# TURN {turn_num} SKILLS & ATTRIBUTES TRAINING ANALYSIS"

        markdown = f"""{title}

## OVERALL SUMMARY

| Metric | Skills | Attributes | Average |
|--------|--------|------------|---------|
| **Attempted** | {data['total_skills_attempted']} | {data['total_attributes_attempted']} | — |
| **Gained/Increased** | {data['total_skills_gained']} | {data['total_attributes_gained']} | — |
| **Success Rate** | {data['skill_rate']:.1f}% | {data['attribute_rate']:.1f}% | — |
| **Per Warrior** | {data['avg_skills_per_warrior']:.2f} | {data['avg_attributes_per_warrior']:.2f} | — |

**Total Warriors Analyzed:** {data['total_warriors']}

---

"""

        if self.include_details_var.get():
            markdown += "## TEAM BREAKDOWN\n\n"

            # Sort teams by manager name, then team name
            sorted_teams = sorted(data['team_data'].items(), key=lambda x: (x[0][0], x[0][1]))

            for (manager_name, team_name), team_stats in sorted_teams:
                num_warriors = len(team_stats["warriors"])

                # Calculate rates
                skill_rate = (team_stats["skills_gained"] / team_stats["skills_attempted"] * 100) if team_stats["skills_attempted"] > 0 else 0
                attr_rate = (team_stats["attributes_gained"] / team_stats["attributes_attempted"] * 100) if team_stats["attributes_attempted"] > 0 else 0

                # Calculate percentages against team max (15 skills, 15 attributes total per team = 3 per warrior)
                skill_pct_vs_team = (team_stats["skills_attempted"] / 15 * 100) if 15 > 0 else 0
                attr_pct_vs_team = (team_stats["attributes_attempted"] / 15 * 100) if 15 > 0 else 0

                markdown += f"""### {manager_name} - {team_name}

| Metric | Skills | Attributes |
|--------|--------|------------|
| Warriors | {num_warriors} | {num_warriors} |
| Attempted | {team_stats['skills_attempted']} | {team_stats['attributes_attempted']} |
| Gained/Increased | {team_stats['skills_gained']} | {team_stats['attributes_gained']} |
| Success Rate | {skill_rate:.1f}% | {attr_rate:.1f}% |
| % of Team Max | {skill_pct_vs_team:.1f}% | {attr_pct_vs_team:.1f}% |

"""

        markdown += "---\n\n"
        markdown += f"*Report Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*\n"
        markdown += f"*Data Source: Turn {turn_num} Fight Results*\n"

        return markdown

    def export_report(self):
        """Export the current report to a markdown file."""
        if self.report_data is None:
            messagebox.showwarning("Warning", "Please generate a report first.")
            return

        selected_manager = self.manager_var.get()
        if selected_manager == "All Managers":
            filename_prefix = f"TURN_{self.report_data['turn']:02d}_TRAINING_REPORT"
        else:
            # Clean manager name for filename
            clean_manager = selected_manager.replace(" ", "_").replace("/", "_")
            filename_prefix = f"TURN_{self.report_data['turn']:02d}_TRAINING_{clean_manager}"

        filename = filedialog.asksaveasfilename(
            defaultextension=".md",
            filetypes=[("Markdown files", "*.md"), ("All files", "*.*")],
            initialfile=f"{filename_prefix}.md"
        )

        if filename:
            try:
                # Generate markdown for export
                markdown = self.generate_markdown(self.report_data, self.report_data['turn'],
                                                 selected_manager if selected_manager != "All Managers" else None)
                with open(filename, 'w') as f:
                    f.write(markdown)
                messagebox.showinfo("Success", f"Report exported to:\n{filename}")
                self.status_label.config(text=f"Report exported to {os.path.basename(filename)}", fg="#00aa00")
            except IOError as e:
                messagebox.showerror("Error", f"Failed to export report:\n{str(e)}")
                self.status_label.config(text="Export failed", fg="#ff0000")
