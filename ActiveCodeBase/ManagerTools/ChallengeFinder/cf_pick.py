"""Shared helpers for the Manager > Team > Warrior pickers."""
import time


def manager_index(teams):
    """Group teams by manager.  Returns (labels, groups): managers sorted A-Z ignoring case, and for each one
    that manager's teams sorted A-Z.  Managers who only run AI teams get an [AI] tag."""
    by = {}
    for t in teams:
        by.setdefault(t.get("manager_name") or "(no manager)", []).append(t)
    names = sorted(by, key=str.lower)
    labels = [n + ("  [AI]" if all(x.get("is_ai") for x in by[n]) else "") for n in names]
    groups = [sorted(by[n], key=lambda x: (x.get("team_name") or "").lower()) for n in names]
    return labels, groups


def type_ahead(cb):
    """Make a read-only combobox jump to the first entry that starts with what you type.

    Type "i" and it goes to the first entry starting with I; keep typing ("is") within a second to narrow it down.
    Works with the box closed (focused) and with the dropdown list open."""
    state = {"buf": "", "t": 0.0}

    def find(ch):
        now = time.time()
        if now - state["t"] > 1.0:
            state["buf"] = ""
        state["t"] = now
        vals = [str(v) for v in cb["values"]]
        low = [v.lower() for v in vals]
        for buf in (state["buf"] + ch.lower(), ch.lower()):     # extend the prefix, else start over with this key
            hit = next((i for i, v in enumerate(low) if v.startswith(buf)), None)
            if hit is not None:
                state["buf"] = buf
                return hit
        return None

    def on_key(e):
        ch = e.char
        if not ch or not ch.isprintable() or ch == " " and not state["buf"]:
            return None
        hit = find(ch)
        if hit is not None and hit != cb.current():
            cb.current(hit)
            cb.event_generate("<<ComboboxSelected>>")
        return "break"

    cb.bind("<KeyPress>", on_key)

    def list_key(ch):
        if not ch or not ch.isprintable():
            return ""
        hit = find(ch)
        if hit is not None:
            lb = f"{cb}.popdown.f.l"
            cb.tk.call(lb, "selection", "clear", 0, "end")
            cb.tk.call(lb, "selection", "set", hit)
            cb.tk.call(lb, "activate", hit)
            cb.tk.call(lb, "see", hit)
        return "break"

    cmd = cb.register(list_key)

    def bind_list():
        try:
            cb.tk.call("bind", f"{cb}.popdown.f.l", "<KeyPress>", f'if {{[{cmd} %A] eq "break"}} break')
        except Exception:
            pass

    cb.configure(postcommand=lambda: cb.after(20, bind_list))
