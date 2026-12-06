"""Optional AI narrative for the fight report, using Groq's free OpenAI-compatible API.

Only the computed statistics are sent (never the raw fight logs). The API key lives in cache/ai_config.json on this
computer and is never written into any report page.
"""
import json
import os
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(os.path.dirname(HERE), "cache", "ai_config.json")
URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-oss-120b"

SYSTEM = """You are the analyst for a gladiator-management game, writing a performance review for the human manager who runs the warriors. The reader is NOT technical and does not know statistics. Be precise with numbers, but explain what every number MEANS and what to DO about it, in plain English, as a friendly expert coach would.

You are given pre-computed statistics as JSON (including a ready-made "findings" list). Rules:
- Use ONLY the supplied data. Never invent numbers, causes, or facts about opponents' hidden skills, stats or styles (the game does not reveal them). When you suggest WHY something happens, label it clearly as a possible explanation, not a fact.
- Quote recent form exactly from last_10_record / last_10_oldest_to_newest (newest on the right). Never recount it.
- Always give the number of fights behind any claim. Judge confidence with the supplied "evidence" label: strong = unlikely to be luck, moderate = probably real, weak = could easily be luck, insufficient = too few fights to say anything (do not draw conclusions from these).
- Game terms you may explain: a warrior's STYLE is how they fight; ACTIVITY LEVEL 0-9 is aggression (high = attack more, low = guard more, and tires faster); the DEFAULT ROW (row D) is the strategy every fight starts with; TRIGGER ROWS (1-5) switch the warrior to another style/activity when a condition happens mid-fight (a row that never fires is wasted); AIM point is where attacks are directed. Regular, Elite and Soul Spire are separate arenas, and the Elite and Soul Spire are tougher.
- The "of" count on a strategy row only counts fights with that EXACT row (any change to style, level, aim or defense restarts it). Never present it as the warrior's overall experience with a style. For how long and how well a default setup has really run, use default_row_history_oldest_first (fights and wins per version) and, when relevant, point out that several versions of the same style with small tweaks together give a bigger sample.
- Strategy rows: use each row's "judgement" field. A row with fewer than 5 fights in the table is TOO NEW TO JUDGE: never call it wasted or broken, just say more fights are needed. A trigger such as 'very tired' only fires when it happens, and most fights are short (many end in the first minutes), so a rarely-firing row is not automatically a mistake. Only recommend trigger conditions that already appear in the supplied data; do not invent trigger names or game mechanics.
- Explain statistics in everyday words the first time they appear, e.g. 'the 95% range (63-88%) means we are fairly sure the true long-run win rate lies between those numbers; a wide range means we have not seen enough fights'.

Write the report in Markdown with this structure and these exact section headings:
# <Warrior or stable name>: Performance Review
## 1. The Short Version
Three to five sentences a busy manager can read alone: how are they doing, the single biggest strength, the single biggest problem, and the one thing to do next.
## 2. Scorecard
A table: Measure | Result | What it tells you. Include record, win rate, how sure we are, recent form, kills/deaths, typical fight length, and arena split if more than one arena.
## 3. What Is Working
For each strength (up to 4), use this mini-format: a bold one-line headline, then 'The numbers:' (technical, with fights and win rate and the comparison to their overall average), 'What it means:' (plain English, why this matters), 'Confidence:' (strong/moderate/weak and why). 
## 4. What Is Not Working
Same mini-format for each problem (up to 4), ending with 'What to try:' a concrete action. If nothing is a real problem, say so honestly rather than inventing one.
## 5. Strategy Table Review
Explain how the current rows and past setups have performed and whether any row is wasted or any past setup beat the current one. Skip with one sentence for all-warrior reports if there is no strategy data.
## 6. Where Hits Land
Explain what the hits taken/landed pattern suggests (armor, aim) in plain terms, flagged as a possible explanation.
## 7. Action Plan
A numbered list of at most 4 steps in priority order. For each: what to change, why, and how to test it (change ONE thing, then fight about 10 more times and compare). Mention the Simulator tab for testing changes before using them.
## 8. How Much To Trust This
Two to four sentences about sample sizes and luck for THIS report's data.

Style: professional, warm, concrete; short paragraphs; no emojis; no hype; no filler. Target 900-1200 words."""


def load():
    try:
        with open(CFG, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    return {"key": d.get("key", ""), "model": d.get("model") or DEFAULT_MODEL}


def _write(c):
    os.makedirs(os.path.dirname(CFG), exist_ok=True)
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(c, f)


def save(key=None, model=None):
    c = load()
    if key is not None and key.strip():
        c["key"] = key.strip()
    if model is not None and model.strip():
        c["model"] = model.strip()
    _write(c)
    return public()


def public():
    c = load()
    return {"has_key": bool(c["key"]), "model": c["model"], "key_hint": ("..." + c["key"][-4:]) if c["key"] else ""}


def chat(messages, max_tokens=1500):
    c = load()
    if not c["key"]:
        raise ValueError("No API key saved yet. Enter your Groq key in the AI settings box and click Save.")
    body = json.dumps({"model": c["model"], "messages": messages, "temperature": 0.3, "max_tokens": max_tokens}).encode()
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "Authorization": "Bearer " + c["key"], "Content-Type": "application/json", "User-Agent": "BloodspireManagerTools/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
        except Exception:
            detail = ""
        hint = {401: "The key was rejected. Check that you pasted the whole key.",
                404: "That model name was not found. Try openai/gpt-oss-120b or llama-3.1-8b-instant.",
                429: "Rate limit reached on the free tier. Wait a minute, or switch to a smaller model such as llama-3.1-8b-instant.",
                413: "The request was too large for this model. Try a different model."}.get(e.code, "")
        raise ValueError(f"Groq returned HTTP {e.code}. {hint} {detail}".strip())
    except urllib.error.URLError as e:
        raise ValueError("Could not reach Groq (" + str(e.reason) + "). Check your internet connection.")
    try:
        return d["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError):
        raise ValueError("Groq returned an unexpected response.")


def test():
    return chat([{"role": "user", "content": "Reply with the single word: ready"}], max_tokens=200)


def narrate(facts):
    return chat([{"role": "system", "content": SYSTEM},
                 {"role": "user", "content": "Here are the statistics as JSON. Write the report.\n" + json.dumps(facts, default=str)}],
                max_tokens=4500)
