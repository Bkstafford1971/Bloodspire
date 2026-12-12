# BLOODSPIRE Admin Utility Suite - User Guide

## Overview

The Admin Utility Suite is a collection of specialized tools for analyzing game data, checking balance, and monitoring gameplay patterns. It's designed exclusively for the game creator to help maintain and improve the BLOODSPIRE game.

---

## Quick Start

### Option 1: Batch File (Windows)
Double-click: `utilities/run_admin_suite.bat`

### Option 2: Command Line
```bash
cd C:\BPClone_Claude
python utilities/admin_utility_launcher.py
```

### Option 3: From Python
```python
from utilities.admin_utility_launcher import AdminUtilityLauncher
import tkinter as tk

root = tk.Tk()
app = AdminUtilityLauncher(root)
root.mainloop()
```

---

## Main Suite Interface

When you launch the utility suite, you'll see a window with:
- **Header** - "BLOODSPIRE Admin Utility Suite" with game branding
- **Tool Selection** - List of available utilities with descriptions
- **Future Tools** - Placeholder for additional analysis tools
- **Status Footer** - Shows current access level

---

## Available Tools

### 1. Permanent Injury Analyzer

**Purpose:** Analyze permanent injury rates and patterns for any turn in the league.

**How to Use:**
1. Click "Permanent Injury Analyzer" from the main menu
2. Enter the turn number you want to analyze (or use the spin box)
3. Configure analysis options:
   - Include injured warriors list (default: ON)
   - Include analysis and insights (default: ON)
4. Click "Generate Report"
5. Review the report preview in the text area
6. Click "Export Report" to save as Markdown file

**Output Format:**
- Markdown (.md) files that can be:
  - Edited in any text editor
  - Converted to HTML using online tools (e.g., Markdown to HTML converters)
  - Viewed in the preview area
  - Shared or archived

**Report Includes:**
- Total injury count and percentage
- Warriors with 1, 2, or 3+ injuries
- Complete list of injured warriors with:
  - Warrior name
  - Team name
  - Manager name
  - Current record (wins-losses-draws)
  - Turn result (WIN/LOSS)
  - Injury location(s)
- Injury location distribution
- Analysis and insights

**Example Analysis Question:**
"Is the permanent injury rate too high in Turn 22? (66.8% of warriors)"
→ Compare against Turns 15-21 to see trends

---

## Report Export & Conversion

### Saving Reports
1. Click "Export Report" after generating an analysis
2. Choose a location and filename
3. Reports are saved as `.md` (Markdown) files

### Converting to HTML

**Method 1: Online Converter**
1. Visit: https://markdowntohtml.com
2. Copy the entire markdown report
3. Paste into the converter
4. Click "Convert"
5. Save the HTML file

**Method 2: Python**
```python
import markdown
with open('TURN_22_INJURY_REPORT.md', 'r') as f:
    html = markdown.markdown(f.read())
with open('TURN_22_INJURY_REPORT.html', 'w') as f:
    f.write(html)
```

**Method 3: VS Code Extensions**
1. Install "Markdown Preview Enhanced" extension
2. Open .md file in VS Code
3. Click preview button (or press Ctrl+Shift+V)
4. Right-click preview and select "Export to HTML"

---

## Data Interpretation

### Understanding Injury Percentages

**Example:** "Turn 22 had 66.8% of warriors injured"
- This means 167 out of 250 warriors sustained at least 1 permanent injury
- Each warrior can have multiple distinct injuries
- This is measured **per turn**, not cumulatively

### Injury Concentration

**Single vs. Multiple Injuries:**
- **1 injury:** Most common pattern (95%+ typically)
- **2 injuries:** Less common (5-10%)
- **3+ injuries:** Rare but increasing trend in recent turns

**What This Means:**
- If 3+ injuries are increasing, the formula may be too aggressive
- If warriors are "stacking" injuries, investigate why

### Comparing Across Turns

**Turns 15-22 Example:**
```
Turn 15: 52.2% injured
Turn 16: 51.7% injured
...
Turn 22: 66.8% injured  ← 14.6% increase!
```

**Interpretation:**
- Clear upward trend suggests permanent injury formula is becoming more impactful
- Investigate if this is intentional or needs adjustment

---

## Tips & Tricks

### Quick Comparisons
1. Generate reports for multiple turns
2. Export each as a separate .md file
3. Open in a spreadsheet to compare percentages side-by-side

### Batch Analysis
To analyze Turns 15-22:
1. Open utility suite
2. Generate Turn 15 report, export
3. Repeat for Turns 16-22
4. Review exported files to identify trends

### Creating an Analysis Document
1. Export multiple turn reports
2. Use an online Markdown editor (e.g., HackMD, Notion)
3. Combine reports into a single document
4. Add your own observations and conclusions
5. Export final document as PDF

---

## Extending the Utility Suite

### Adding New Tools

The utility suite is designed to be extensible. To add a new analysis tool:

1. **Create a new file** in `utilities/` folder
2. **Write a class** that inherits from tkinter.Toplevel
3. **Implement analysis logic** specific to your tool
4. **Generate output** in Markdown format
5. **Add to launcher** in `admin_utility_launcher.py`

### Template for New Tools

```python
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

class MyNewAnalyzer:
    def __init__(self, parent):
        self.parent = parent
        self.window = tk.Toplevel(parent)
        self.window.title("My Analyzer Tool")
        self.window.geometry("700x600")
        self.window.configure(bg="#1a1a2e")
        self.setup_ui()
        
    def setup_ui(self):
        # Build your UI here
        pass
        
    def analyze(self):
        # Perform your analysis
        pass
        
    def generate_markdown(self):
        # Generate markdown report
        return markdown_string
```

### Future Tool Ideas
- Combat Balance Analyzer (win rates by warrior class/race)
- Warrior Stats Analyzer (attribute distribution outliers)
- Team Performance Tracker (wins/losses by team)
- Victory Pattern Analysis (which strategies work best)
- Race & Class Balance Checker (fairness across options)

---

## Troubleshooting

### "Python not found" Error
- Ensure Python 3.7+ is installed
- Add Python to your system PATH
- Or run from Command Prompt after navigating to the directory

### Tool Won't Launch
- Check that all files are in the `utilities/` folder
- Ensure `admin_utility_launcher.py` and other files are present
- Try running from Command Prompt to see error messages

### Report Looks Incomplete
- Check "Include injured warriors list" option if you want the full list
- Check "Include analysis and insights" for interpretation
- Export and review the full markdown file (preview may be scrolled)

### Can't Export Report
- Ensure you've generated a report first
- Check that the save location is writable
- Try saving to Desktop or Documents folder

---

## Security & Privacy

- **Local Only:** All tools operate on local game files
- **No Internet:** No data is transmitted externally
- **Creator Access:** Tools are password-protected (in future versions)
- **Audit Trail:** All analysis is local and not logged externally

---

## Keyboard Shortcuts (Planned)

Future versions may include:
- `Ctrl+Q` - Exit suite
- `Ctrl+E` - Export report
- `Ctrl+N` - New analysis
- `Ctrl+T` - Switch tools

---

## Support & Feedback

For issues, suggestions, or new tool ideas:
1. Open an issue in the game repository
2. Document what tool, what action, what went wrong
3. Include turn numbers if relevant
4. Attach exported reports if helpful

---

## Version History

**v1.0.0** (2026-07-17)
- Initial release with Permanent Injury Analyzer
- Admin utility launcher framework
- Markdown export functionality
- Documentation and guides

---

*Last Updated: 2026-07-17*
*For: BLOODSPIRE Game Creator*
