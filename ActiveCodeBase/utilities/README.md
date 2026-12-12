# BLOODSPIRE Admin Utility Suite

A collection of administrative tools for analyzing game balance, statistics, and gameplay patterns.

**For Game Creator Use Only**

---

## Available Tools

### 1. Permanent Injury Analyzer
Analyzes permanent injury rates across a specified turn.

**Features:**
- Select any turn number to analyze
- View injured warrior list with team, manager, and injury details
- See injury location distribution
- Export reports to Markdown format
- Optional detailed analysis

---

### 2. Skills & Attributes Training Analyzer
Analyzes skill and attribute training success rates across a specified turn.

**Features:**
- Select any turn number to analyze
- View overall training statistics across the arena
- See per-manager and per-team training breakdown
- Calculate success rates for skills and attributes
- Compare performance across teams
- Export reports to Markdown format

**Report Includes:**
- Overall summary with:
  - Total skills/attributes attempted and gained
  - Learning success rates
  - Average training per warrior
- Per-manager breakdown showing:
  - Team name and warrior count
  - Skills attempted vs. gained
  - Attributes attempted vs. gained
  - Success rates for each category
  - Performance vs. team maximum
  - Average per warrior metrics

---

## Running the Admin Suite

### Method 1: Direct Launch
```bash
python utilities/admin_utility_launcher.py
```

### Method 2: From Game Root
```bash
cd C:\BPClone_Claude
python utilities/admin_utility_launcher.py
```

---

## Output Format

All reports are generated in **Markdown format** (.md) which can be:
- Viewed directly in any text editor
- Exported and converted to HTML using online converters
- Imported into documentation systems
- Version controlled in Git

---

## Adding New Utilities

To add a new utility tool:

1. Create a new Python file in the `utilities/` folder (e.g., `my_analyzer.py`)
2. Create a class that accepts a parent window:
   ```python
   class MyAnalyzer:
       def __init__(self, parent):
           self.parent = parent
           self.window = tk.Toplevel(parent)
           # ... setup UI
   ```
3. Import it in `admin_utility_launcher.py`:
   ```python
   from utilities.my_analyzer import MyAnalyzer
   ```
4. Add a button in the launcher's `setup_ui()` method:
   ```python
   self.create_utility_button(
       buttons_frame,
       "My Analyzer",
       "Description of what this tool does",
       self.launch_my_analyzer
   )
   ```
5. Create the launch method:
   ```python
   def launch_my_analyzer(self):
       analyzer = MyAnalyzer(self.root)
   ```

---

## Requirements

- Python 3.7+
- tkinter (included with Python)
- No external dependencies required

---

## Security Notes

- These tools are only available to the game creator
- All data remains local to the game installation
- No data is transmitted externally
- Reports are exported in readable Markdown format

---

## Future Tools (Planned)

- Combat Balance Analyzer
- Warrior Stats Analyzer
- Team Performance Tracker
- Victory/Loss Pattern Analysis
- Race & Class Balance Checker

---

*Last Updated: 2026-07-17*
