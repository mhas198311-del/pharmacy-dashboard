"""Cheques entered in our system: list, sequence check, day-by-day cover."""
from .models import Cheque, Setting
from . import db

STATUSES = ["صادر", "مسلّم", "مصروف", "راجع", "ملغى"]
OPEN = ("صادر", "مسلّم")          # still to be cashed from the bank


def bank_balance():
    s = db.session.get(Setting, "bank_balance")
    try:
        return float(s.value) if s else 0.0
    except ValueError:
        return 0.0


def sequence_note(cheques):
    """Missing numbers in the printed range and duplicates (cancelled count
    as present). Only numeric cheque numbers are checked."""
    nums = [c.number for c in cheques if c.number.isdigit() and c.kind != "يدوي"]   # printed book only
    if not nums:
        return "ما في شيكات لسا", True
    ints = [int(n) for n in nums]
    width = max(len(n) for n in nums)
    lo, hi = min(ints), max(ints)
    seen, dup = set(), set()
    for n in ints:
        (dup if n in seen else seen).add(n)
    missing = [n for n in range(lo, hi + 1) if n not in seen]
    f = lambda n: str(n).zfill(width)
    parts = ["التسلسل %s – %s" % (f(lo), f(hi))]
    parts.append("ناقص: " + "، ".join(map(f, missing[:10])) + (" …" if len(missing) > 10 else "")
                 if missing else "كامل ✓")
    parts.append("مكرر: " + "، ".join(map(f, sorted(dup))) if dup else "ما في مكرر ✓")
    return " · ".join(parts), not missing and not dup


def day_by_day(cheques, balance):
    """Open cheques grouped by due date with the bank balance after each day."""
    days = {}
    for c in cheques:
        if c.status in OPEN:
            days[c.due_date] = days.get(c.due_date, 0.0) + c.amount
    out, run, short_from = [], balance, None
    for d in sorted(days):
        run -= days[d]
        out.append({"day": d, "total": days[d], "after": run})
        if run < 0 and short_from is None:
            short_from = (d, -run)
    return out, short_from
