#!/usr/bin/env python3
# =============================================================================
# Build Blueprint Analyzer Utility
# =============================================================================
# Analyzes manager warrior creation patterns by race.
# Shows initial stat blueprints and current stat progression for each race.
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


class BuildBlueprintAnalyzer:
    """Analyzes manager warrior creation blueprints by race."""

    def __init__(self, parent):
        """Initialize the build blueprint analyzer."""
        self.parent = parent
        self.window = tk.Toplevel(parent)
        self.window.title("Manager Build Blueprint Analyzer")
        self.window.geometry("900x700")
        self.window.configure(bg="#1a1a2e")

        self.league_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "saves", "league"
        )

        self.current_turn = self._get_latest_turn()
        self.blueprint_data = {}
        self.all_managers = []
        self.all_races = []

        self.setup_ui()
        self.load_blueprints()

    def _get_latest_turn(self):
        """Get the latest turn number."""
        try:
            turns = [d for d in os.listdir(self.league_dir)
                     if d.startswith("turn_") and os.path.isdir(os.path.join(self.league_dir, d))]
            if turns:
                turn_nums = [int(t.split("_")[1]) for t in turns]
                return max(turn_nums)
        except:
            pass
        return 22  # Default fallback

    def setup_ui(self):
        """Set up the analyzer UI."""

        # Header
        header = tk.Frame(self.window, bg="#16213e", height=60)
        header.pack(fill=tk.X, padx=0, pady=0)
        header.pack_propagate(False)

        title = tk.Label(
            header,
            text="Manager Build Blueprint Analyzer",
            font=("Arial", 14, "bold"),
            bg="#16213e",
            fg="#e94560"
        )
        title.pack(pady=8)

        # Content frame
        content = tk.Frame(self.window, bg="#1a1a2e")
        content.pack(fill=tk.BOTH, expand=True, padx=20, pady=20)

        # Selection frame
        selection_frame = tk.Frame(content, bg="#1a1a2e")
        selection_frame.pack(fill=tk.X, pady=(0, 15))

        # Manager selection
        tk.Label(
            selection_frame,
            text="Manager:",
            font=("Arial", 11, "bold"),
            bg="#1a1a2e",
            fg="#ffffff"
        ).pack(side=tk.LEFT, padx=(0, 10))

        self.manager_var = tk.StringVar()
        self.manager_combo = ttk.Combobox(
            selection_frame,
            textvariable=self.manager_var,
            width=25,
            font=("Arial", 11),
            state="readonly"
        )
        self.manager_combo.pack(side=tk.LEFT, padx=5)
        self.manager_combo['values'] = ["All Managers"]
        self.manager_combo.set("All Managers")
        self.manager_combo.bind("<<ComboboxSelected>>", self._on_manager_change)

        # Race selection
        tk.Label(
            selection_frame,
            text="Race:",
            font=("Arial", 11, "bold"),
            bg="#1a1a2e",
            fg="#ffffff"
        ).pack(side=tk.LEFT, padx=(20, 10))

        self.race_var = tk.StringVar()
        self.race_combo = ttk.Combobox(
            selection_frame,
            textvariable=self.race_var,
            width=20,
            font=("Arial", 11),
            state="readonly"
        )
        self.race_combo.pack(side=tk.LEFT, padx=5)
        self.race_combo['values'] = ["All Races"]
        self.race_combo.set("All Races")

        # Analyze button
        analyze_btn = tk.Button(
            selection_frame,
            text="Analyze",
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
        analyze_btn.pack(side=tk.LEFT, padx=20)

        # Status frame
        status_frame = tk.Frame(content, bg="#1a1a2e")
        status_frame.pack(fill=tk.X, pady=(0, 15))

        self.status_label = tk.Label(
            status_frame,
            text="Loading blueprints...",
            font=("Arial", 10),
            bg="#1a1a2e",
            fg="#cccccc"
        )
        self.status_label.pack(anchor="w")

        # Output area
        output_label = tk.Label(
            content,
            text="Build Blueprint Report:",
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

        # Buttons frame
        buttons_frame = tk.Frame(content, bg="#1a1a2e")
        buttons_frame.pack(fill=tk.X, pady=(15, 0))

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

    def load_blueprints(self):
        """Load all blueprint data from result files, keeping only latest version of each warrior."""
        temp_warriors = {}  # Store by "manager_name_warrior_name" key
        managers_set = set()
        races_set = set()

        # Scan all turns from latest to earliest
        try:
            all_turns = sorted([d for d in os.listdir(self.league_dir)
                               if d.startswith("turn_") and os.path.isdir(os.path.join(self.league_dir, d))],
                              reverse=True)
        except:
            all_turns = []

        if not all_turns:
            self.status_label.config(text="No turn directories found", fg="#ff0000")
            return

        # Scan result files from all turns to get warrior data (latest first)
        for turn_dir_name in all_turns:
            turn_dir = os.path.join(self.league_dir, turn_dir_name)
            if not os.path.exists(turn_dir):
                continue

            for filename in os.listdir(turn_dir):
                if filename.startswith("result_") and filename.endswith(".json"):
                    filepath = os.path.join(turn_dir, filename)
                    try:
                        with open(filepath, 'r') as f:
                            fight_data = json.load(f)

                        manager_name = fight_data.get("manager_name", "Unknown")
                        team_data = fight_data.get("team", {})

                        if not manager_name or not team_data:
                            continue

                        managers_set.add(manager_name)

                        # Process warriors from the team section
                        warriors = team_data.get("warriors", [])
                        for warrior in warriors[:5]:  # Only first 5 warriors (the team's warriors)
                            warrior_id = warrior.get("warrior_id")
                            warrior_name = warrior.get("name", "Unknown")
                            race = warrior.get("race", "Unknown")
                            races_set.add(race)

                            if not warrior_name:
                                continue

                            # Get initial and current stats
                            initial_stats = warrior.get("initial_stats", {})
                            current_size = warrior.get("size", 0)

                            # Size is not trainable - if initial is 0 or missing, use current as initial
                            if not initial_stats.get("size") or initial_stats.get("size") == 0:
                                initial_stats["size"] = current_size

                            current_stats = {
                                "strength": warrior.get("strength", 0),
                                "dexterity": warrior.get("dexterity", 0),
                                "constitution": warrior.get("constitution", 0),
                                "intelligence": warrior.get("intelligence", 0),
                                "presence": warrior.get("presence", 0),
                                "size": current_size,
                            }

                            # Use warrior name as key instead of ID (to handle clones/reincarnations)
                            warrior_key = f"{manager_name}_{warrior_name}"

                            # Only store if we haven't seen this warrior yet (first occurrence is latest)
                            if warrior_key not in temp_warriors:
                                warrior_info = {
                                    "name": warrior_name,
                                    "warrior_id": warrior_id,
                                    "race": race,
                                    "initial_stats": initial_stats,
                                    "current_stats": current_stats,
                                    "manager_name": manager_name,
                                    "wins": warrior.get("wins", 0),
                                    "losses": warrior.get("losses", 0),
                                    "kills": warrior.get("kills", 0),
                                }

                                temp_warriors[warrior_key] = warrior_info

                    except (json.JSONDecodeError, KeyError):
                        pass

        # Now reorganize into the final structure
        self.blueprint_data = {}
        for manager_name in managers_set:
            self.blueprint_data[manager_name] = {
                "warriors": {},
                "races": defaultdict(list)
            }

        # Process temp warriors and group by manager and race
        for warrior_key, warrior_info in temp_warriors.items():
            manager_name = warrior_info["manager_name"]
            warrior_id = warrior_info["warrior_id"]
            race = warrior_info["race"]

            # Store in warriors dict with warrior_id as key
            self.blueprint_data[manager_name]["warriors"][warrior_id] = warrior_info
            # Add to race group
            self.blueprint_data[manager_name]["races"][race].append(warrior_info)

        # Update UI with loaded managers and races
        self.all_managers = sorted(list(managers_set))
        self.all_races = sorted(list(races_set))

        manager_values = ["All Managers"] + self.all_managers
        self.manager_combo['values'] = manager_values
        self.manager_combo.set("All Managers")

        race_values = ["All Races"] + self.all_races
        self.race_combo['values'] = race_values
        self.race_combo.set("All Races")

        self.status_label.config(
            text=f"Loaded {len(self.all_managers)} managers, {len(self.all_races)} races",
            fg="#00aa00"
        )

    def _on_manager_change(self, event=None):
        """Update race list when manager changes."""
        manager = self.manager_var.get()
        if manager == "All Managers":
            race_values = ["All Races"] + self.all_races
        else:
            races = set()
            if manager in self.blueprint_data:
                races = set(self.blueprint_data[manager]["races"].keys())
            race_values = ["All Races"] + sorted(list(races))

        self.race_combo['values'] = race_values
        self.race_combo.set("All Races")

    def _calculate_averages(self, warriors):
        """Calculate average stats for a list of warriors."""
        if not warriors:
            return None

        attributes = ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]
        averages = {}

        for attr in attributes:
            values = []
            for warrior in warriors:
                initial_stats = warrior.get("initial_stats", {})
                if attr in initial_stats:
                    values.append(initial_stats[attr])

            if values:
                averages[attr] = sum(values) / len(values)
            else:
                averages[attr] = 0

        return averages

    def _calculate_current_averages(self, warriors):
        """Calculate average current stats for a list of warriors."""
        if not warriors:
            return None

        attributes = ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]
        averages = {}

        for attr in attributes:
            values = []
            for warrior in warriors:
                current_stats = warrior.get("current_stats", {})
                if attr in current_stats:
                    values.append(current_stats[attr])

            if values:
                averages[attr] = sum(values) / len(values)
            else:
                averages[attr] = 0

        return averages

    def generate_report(self):
        """Generate the blueprint analysis report."""
        manager = self.manager_var.get()
        race = self.race_var.get()

        lines = []

        # Title
        if manager == "All Managers" and race == "All Races":
            lines.append("=" * 100)
            lines.append("ARENA-WIDE BUILD BLUEPRINT ANALYSIS".center(100))
            lines.append("=" * 100)
        else:
            lines.append("=" * 100)
            title = f"BUILD BLUEPRINT: {manager}"
            if race != "All Races":
                title += f" - {race}"
            lines.append(title.center(100))
            lines.append("=" * 100)

        lines.append("")

        # Generate report based on selections
        if manager == "All Managers" and race == "All Races":
            self._generate_arena_wide_report(lines)
        elif manager == "All Managers":
            self._generate_race_across_managers_report(lines, race)
        elif race == "All Races":
            self._generate_manager_all_races_report(lines, manager)
        else:
            self._generate_manager_race_report(lines, manager, race)

        lines.append("")
        lines.append("=" * 100)
        lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}".rjust(100))
        lines.append("=" * 100)

        # Display report
        self.output_text.config(state=tk.NORMAL)
        self.output_text.delete(1.0, tk.END)
        self.output_text.insert(1.0, "\n".join(lines))
        self.output_text.config(state=tk.DISABLED)

    def _generate_arena_wide_report(self, lines):
        """Generate arena-wide report showing all managers and races."""
        for manager_name in sorted(self.blueprint_data.keys()):
            manager_races = self.blueprint_data[manager_name]["races"]
            lines.append(f"\n{manager_name}")
            lines.append("-" * 100)

            for race in sorted(manager_races.keys()):
                warriors = manager_races[race]
                initial_avg = self._calculate_averages(warriors)
                current_avg = self._calculate_current_averages(warriors)

                lines.append(f"  {race} ({len(warriors)} warriors)")
                lines.append(f"  {'Attribute':<15} {'Initial Avg':>15} {'Current Avg':>15} {'Total Gain':>15}")
                lines.append(f"  {'-' * 62}")

                if initial_avg and current_avg:
                    for attr in ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]:
                        initial = initial_avg.get(attr, 0)
                        current = current_avg.get(attr, 0)
                        gain = current - initial
                        lines.append(f"  {attr.capitalize():<15} {initial:>15.1f} {current:>15.1f} {gain:>15.1f}")

                lines.append("")

    def _generate_race_across_managers_report(self, lines, race):
        """Generate report showing a specific race across all managers."""
        lines.append(f"Race: {race} (Across All Managers)\n")

        for manager_name in sorted(self.blueprint_data.keys()):
            manager_races = self.blueprint_data[manager_name]["races"]
            if race not in manager_races:
                continue

            warriors = manager_races[race]
            initial_avg = self._calculate_averages(warriors)
            current_avg = self._calculate_current_averages(warriors)

            lines.append(f"{manager_name} ({len(warriors)} {race} warriors)")
            lines.append(f"{'Attribute':<15} {'Initial Avg':>15} {'Current Avg':>15} {'Total Gain':>15}")
            lines.append(f"{'-' * 62}")

            if initial_avg and current_avg:
                for attr in ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]:
                    initial = initial_avg.get(attr, 0)
                    current = current_avg.get(attr, 0)
                    gain = current - initial
                    lines.append(f"{attr.capitalize():<15} {initial:>15.1f} {current:>15.1f} {gain:>15.1f}")

            lines.append("")

    def _generate_manager_all_races_report(self, lines, manager):
        """Generate report showing all races for a specific manager."""
        if manager not in self.blueprint_data:
            lines.append("No data found for this manager")
            return

        manager_data = self.blueprint_data[manager]
        manager_races = manager_data["races"]

        lines.append(f"\nTotal Warriors for {manager}: {len(manager_data['warriors'])}\n")

        for race in sorted(manager_races.keys()):
            warriors = manager_races[race]
            initial_avg = self._calculate_averages(warriors)
            current_avg = self._calculate_current_averages(warriors)

            lines.append(f"\n{race} ({len(warriors)} warriors)")
            lines.append(f"{'Attribute':<15} {'Initial Avg':>15} {'Current Avg':>15} {'Total Gain':>15}")
            lines.append(f"{'-' * 62}")

            if initial_avg and current_avg:
                for attr in ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]:
                    initial = initial_avg.get(attr, 0)
                    current = current_avg.get(attr, 0)
                    gain = current - initial
                    lines.append(f"{attr.capitalize():<15} {initial:>15.1f} {current:>15.1f} {gain:>15.1f}")

            lines.append("")

    def _pluralize_race(self, race):
        """Convert race name to proper plural form."""
        plurals = {
            "Elf": "Elves",
            "Dwarf": "Dwarves",
            "Halfling": "Halflings",
            "Human": "Humans",
            "Half-Orc": "Half-Orcs",
            "Half-Elf": "Half-Elves",
            "Gnome": "Gnomes",
            "Goblin": "Goblins",
            "Orc": "Orcs",
            "Lizardfolk": "Lizardfolk",
            "Tabaxi": "Tabaxi",
        }
        return plurals.get(race, race + "s")

    def _calculate_race_record(self, warriors):
        """Calculate combined wins, losses, and kills for a group of warriors."""
        total_wins = 0
        total_losses = 0
        total_kills = 0

        for warrior in warriors:
            # Get from initial_stats or current_stats
            # We'll need to read from result files to get accurate records
            # For now, store in warrior_info during load
            total_wins += warrior.get("wins", 0)
            total_losses += warrior.get("losses", 0)
            total_kills += warrior.get("kills", 0)

        return total_wins, total_losses, total_kills

    def _generate_manager_race_report(self, lines, manager, race):
        """Generate detailed report for a specific manager and race."""
        if manager not in self.blueprint_data:
            lines.append("No data found for this manager")
            return

        manager_races = self.blueprint_data[manager]["races"]
        if race not in manager_races:
            lines.append(f"No {race} warriors found for {manager}")
            return

        warriors = manager_races[race]
        initial_avg = self._calculate_averages(warriors)
        current_avg = self._calculate_current_averages(warriors)

        # Calculate combined record
        total_wins, total_losses, total_kills = self._calculate_race_record(warriors)
        race_plural = self._pluralize_race(race)

        lines.append(f"\nTotal record for all {race_plural} - {total_wins}-{total_losses}-{total_kills}")
        lines.append("")
        lines.append(f"Build Blueprint Summary ({len(warriors)} warriors)")
        lines.append(f"{'Attribute':<15} {'Initial Avg':>15} {'Current Avg':>15} {'Total Gain':>15}")
        lines.append(f"{'-' * 62}")

        if initial_avg and current_avg:
            for attr in ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]:
                initial = initial_avg.get(attr, 0)
                current = current_avg.get(attr, 0)
                gain = current - initial
                lines.append(f"{attr.capitalize():<15} {initial:>15.1f} {current:>15.1f} {gain:>15.1f}")

        lines.append(f"\n\nIndividual {race} Warriors Details:")
        lines.append("")

        for warrior in sorted(warriors, key=lambda w: w['name']):
            name = warrior['name']
            initial = warrior['initial_stats']
            current = warrior['current_stats']

            lines.append(f"{name} (ID: {warrior['warrior_id']})")
            lines.append(f"  {'Attribute':<15} {'Initial':>12} {'Current':>12} {'Gain':>12}")
            lines.append(f"  {'-' * 54}")

            for attr in ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]:
                init_val = initial.get(attr, 0)
                curr_val = current.get(attr, 0)
                gain = curr_val - init_val
                lines.append(f"  {attr.capitalize():<15} {init_val:>12.1f} {curr_val:>12.1f} {gain:>12.1f}")

            lines.append("")

    def export_report(self):
        """Export the current report to a markdown file."""
        report_text = self.output_text.get(1.0, tk.END)

        if not report_text.strip():
            messagebox.showwarning("Warning", "Please generate a report first.")
            return

        manager = self.manager_var.get()
        race = self.race_var.get()

        # Generate filename
        if manager == "All Managers" and race == "All Races":
            filename_prefix = "BUILD_BLUEPRINT_ARENA_ANALYSIS"
        elif manager == "All Managers":
            clean_race = race.replace(" ", "_").replace("-", "_")
            filename_prefix = f"BUILD_BLUEPRINT_{clean_race}_ALL_MANAGERS"
        elif race == "All Races":
            clean_manager = manager.replace(" ", "_").replace("/", "_")
            filename_prefix = f"BUILD_BLUEPRINT_{clean_manager}_ALL_RACES"
        else:
            clean_manager = manager.replace(" ", "_").replace("/", "_")
            clean_race = race.replace(" ", "_").replace("-", "_")
            filename_prefix = f"BUILD_BLUEPRINT_{clean_manager}_{clean_race}"

        filename = filedialog.asksaveasfilename(
            defaultextension=".md",
            filetypes=[("Markdown files", "*.md"), ("All files", "*.*")],
            initialfile=f"{filename_prefix}.md"
        )

        if filename:
            try:
                # If exporting "All Managers + All Races", add detailed warrior breakdown
                export_text = report_text
                if manager == "All Managers" and race == "All Races":
                    export_text += self._generate_detailed_export()

                with open(filename, 'w') as f:
                    f.write(export_text)
                messagebox.showinfo("Success", f"Report exported to:\n{filename}")
            except IOError as e:
                messagebox.showerror("Error", f"Failed to export report:\n{str(e)}")

    def _generate_detailed_export(self):
        """Generate detailed warrior breakdown for export."""
        lines = []
        lines.append("\n\n")
        lines.append("=" * 100)
        lines.append("DETAILED WARRIOR BREAKDOWN BY MANAGER AND RACE".center(100))
        lines.append("=" * 100)
        lines.append("")

        # Iterate through each manager and their races
        for manager_name in sorted(self.blueprint_data.keys()):
            manager_races = self.blueprint_data[manager_name]["races"]

            lines.append(f"\n## {manager_name}")
            lines.append("")

            for race in sorted(manager_races.keys()):
                warriors = manager_races[race]

                lines.append(f"### {race}")
                lines.append(f"**Total Warriors:** {len(warriors)}")
                lines.append("")

                # Calculate record
                total_wins, total_losses, total_kills = self._calculate_race_record(warriors)
                race_plural = self._pluralize_race(race)
                lines.append(f"**Record:** {total_wins}-{total_losses}-{total_kills}")
                lines.append("")

                # Calculate averages
                initial_avg = self._calculate_averages(warriors)
                current_avg = self._calculate_current_averages(warriors)

                lines.append(f"**Average Stats:**")
                lines.append(f"| Attribute | Initial | Current | Gain |")
                lines.append(f"|-----------|---------|---------|------|")

                if initial_avg and current_avg:
                    for attr in ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]:
                        initial = initial_avg.get(attr, 0)
                        current = current_avg.get(attr, 0)
                        gain = current - initial
                        lines.append(f"| {attr.capitalize()} | {initial:.1f} | {current:.1f} | {gain:.1f} |")

                lines.append("")
                lines.append(f"**Individual Warriors:**")
                lines.append("")

                for warrior in sorted(warriors, key=lambda w: w['name']):
                    name = warrior['name']
                    initial = warrior['initial_stats']
                    current = warrior['current_stats']

                    lines.append(f"#### {name} (ID: {warrior['warrior_id']})")
                    lines.append(f"| Attribute | Initial | Current | Gain |")
                    lines.append(f"|-----------|---------|---------|------|")

                    for attr in ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]:
                        init_val = initial.get(attr, 0)
                        curr_val = current.get(attr, 0)
                        gain = curr_val - init_val
                        lines.append(f"| {attr.capitalize()} | {init_val:.0f} | {curr_val:.0f} | {gain:.0f} |")

                    lines.append("")

        return "\n".join(lines)
