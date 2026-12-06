"""tool_paths.py - finds the game folder and the saves folder wherever the ManagerTools folder is.

The tools keep their own settings.json files. A value that is blank, or points at a folder that does
not exist (for example a path copied from another PC), is replaced here with a sensible default, so
this whole folder can be copied to another machine and just work.

  game_dir()    the folder that holds combat.py and warrior.py (the game / server folder)
  saves_dir()   the saves folder: <game>/saves when it exists, else ChallengeFinder/server_data
  resolve(value, default)   `value` if it is an existing folder, else `default`

Environment variables BS_ENGINE_DIR and BS_SAVES_DIR (set by the Manager Hub) win when they point at a
real folder. Standard library only.
"""
import os

TOOLS = os.path.dirname(os.path.abspath(__file__))        # the ManagerTools folder


def _has_game(d):
    return os.path.isfile(os.path.join(d, "combat.py")) and os.path.isfile(os.path.join(d, "warrior.py"))


def _has_saves(d):
    return os.path.isdir(os.path.join(d, "teams")) or os.path.isdir(os.path.join(d, "league"))


def game_dir(start=None):
    """The game folder: BS_ENGINE_DIR if valid, else the nearest parent of `start` (default: this folder)."""
    env = os.environ.get("BS_ENGINE_DIR", "").strip()
    if env and _has_game(env):
        return os.path.normpath(env)
    d = os.path.abspath(start or TOOLS)
    for _ in range(5):
        if _has_game(d):
            return d
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    return ""


def saves_dir():
    """BS_SAVES_DIR if valid, else <game>/saves, else the downloaded server snapshot, else ''."""
    env = os.environ.get("BS_SAVES_DIR", "").strip()
    if env and os.path.isdir(env):
        return os.path.normpath(env)
    g = game_dir()
    cands = []
    if g:
        cands.append(os.path.join(g, "saves"))
    cands.append(os.path.join(TOOLS, "ChallengeFinder", "server_data"))
    for c in cands:
        if _has_saves(c):
            return os.path.normpath(c)
    return ""


def resolve(value, default):
    """`value` if it names an existing folder, otherwise `default` (a string or a callable)."""
    if value and os.path.isdir(str(value)):
        return value
    return default() if callable(default) else default
