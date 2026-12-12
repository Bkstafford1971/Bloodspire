#!/usr/bin/env python3
# =============================================================================
# BLOODSPIRE Admin Utility Launcher
# =============================================================================
# A centralized admin tool suite for game analysis, balance checking, and
# gameplay monitoring. Only available to the game creator.
#
# This launcher provides a UI to access various analysis tools and utilities.
# =============================================================================

import tkinter as tk
from tkinter import ttk, messagebox
import sys
import os

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import available utilities
from utilities.injury_analyzer import InjuryAnalyzer
from utilities.training_analyzer import TrainingAnalyzer
from utilities.build_blueprint_analyzer import BuildBlueprintAnalyzer


class AdminUtilityLauncher:
    """Main launcher window for admin utilities."""

    def __init__(self, root):
        self.root = root
        self.root.title("BLOODSPIRE Admin Utility Suite")
        self.root.geometry("600x400")
        self.root.configure(bg="#1a1a2e")

        # Set window icon (will use default if file doesn't exist)
        try:
            self.root.iconbitmap("Bloodspire.png")
        except:
            pass

        self.setup_ui()

    def setup_ui(self):
        """Set up the main UI layout."""

        # Header
        header_frame = tk.Frame(self.root, bg="#16213e", height=80)
        header_frame.pack(fill=tk.X, padx=0, pady=0)
        header_frame.pack_propagate(False)

        title_label = tk.Label(
            header_frame,
            text="BLOODSPIRE Admin Utility Suite",
            font=("Arial", 18, "bold"),
            bg="#16213e",
            fg="#e94560"
        )
        title_label.pack(pady=15)

        subtitle_label = tk.Label(
            header_frame,
            text="Game Balance & Analysis Tools",
            font=("Arial", 10),
            bg="#16213e",
            fg="#cccccc"
        )
        subtitle_label.pack()

        # Main content frame
        content_frame = tk.Frame(self.root, bg="#1a1a2e")
        content_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=20)

        # Instructions
        instructions = tk.Label(
            content_frame,
            text="Select a utility tool to run:",
            font=("Arial", 11, "bold"),
            bg="#1a1a2e",
            fg="#ffffff"
        )
        instructions.pack(anchor="w", pady=(0, 15))

        # Utility buttons frame
        buttons_frame = tk.Frame(content_frame, bg="#1a1a2e")
        buttons_frame.pack(fill=tk.BOTH, expand=True)

        # Injury Analyzer Button
        self.create_utility_button(
            buttons_frame,
            "Permanent Injury Analyzer",
            "Analyze permanent injury rates and patterns by turn",
            self.launch_injury_analyzer
        )

        # Training Analyzer Button
        self.create_utility_button(
            buttons_frame,
            "Skills & Attributes Training Analyzer",
            "Analyze skill and attribute training success rates by turn and manager",
            self.launch_training_analyzer
        )

        # Build Blueprint Analyzer Button
        self.create_utility_button(
            buttons_frame,
            "Manager Build Blueprint Analyzer",
            "Analyze warrior creation patterns by manager and race to see build blueprints",
            self.launch_build_blueprint_analyzer
        )

        # Separator
        ttk.Separator(buttons_frame, orient="horizontal").pack(fill=tk.X, pady=15)

        # Placeholder for future tools
        future_label = tk.Label(
            buttons_frame,
            text="Future Tools:",
            font=("Arial", 10, "bold"),
            bg="#1a1a2e",
            fg="#cccccc"
        )
        future_label.pack(anchor="w", pady=(10, 5))

        self.create_utility_button(
            buttons_frame,
            "Combat Balance Analyzer",
            "Coming Soon - Analyze combat win rates and power balance",
            lambda: messagebox.showinfo("Coming Soon", "This tool is in development.")
        )

        self.create_utility_button(
            buttons_frame,
            "Warrior Stats Analyzer",
            "Coming Soon - Analyze warrior attribute distributions and outliers",
            lambda: messagebox.showinfo("Coming Soon", "This tool is in development.")
        )

        # Footer
        footer_frame = tk.Frame(self.root, bg="#16213e", height=40)
        footer_frame.pack(fill=tk.X, side=tk.BOTTOM, padx=0, pady=0)
        footer_frame.pack_propagate(False)

        footer_label = tk.Label(
            footer_frame,
            text="Admin Tools Only - Game Creator Access",
            font=("Arial", 9),
            bg="#16213e",
            fg="#888888"
        )
        footer_label.pack(pady=8)

    def create_utility_button(self, parent, title, description, callback):
        """Create a styled utility button with description."""

        button_frame = tk.Frame(parent, bg="#2d2d44", relief=tk.RAISED, bd=1)
        button_frame.pack(fill=tk.X, pady=8)

        button = tk.Button(
            button_frame,
            text=f"▶ {title}",
            font=("Arial", 11, "bold"),
            bg="#2d2d44",
            fg="#e94560",
            activebackground="#16213e",
            activeforeground="#ff6b7a",
            relief=tk.FLAT,
            cursor="hand2",
            command=callback,
            anchor="w",
            padx=15,
            pady=8
        )
        button.pack(fill=tk.X)

        desc_label = tk.Label(
            button_frame,
            text=description,
            font=("Arial", 9),
            bg="#2d2d44",
            fg="#aaaaaa",
            anchor="w",
            padx=30
        )
        desc_label.pack(fill=tk.X, pady=(0, 8))

    def launch_injury_analyzer(self):
        """Launch the Injury Analyzer utility."""
        analyzer = InjuryAnalyzer(self.root)

    def launch_training_analyzer(self):
        """Launch the Training Analyzer utility."""
        analyzer = TrainingAnalyzer(self.root)

    def launch_build_blueprint_analyzer(self):
        """Launch the Build Blueprint Analyzer utility."""
        analyzer = BuildBlueprintAnalyzer(self.root)


def main():
    """Entry point for the admin utility launcher."""
    root = tk.Tk()
    app = AdminUtilityLauncher(root)
    root.mainloop()


if __name__ == "__main__":
    main()
