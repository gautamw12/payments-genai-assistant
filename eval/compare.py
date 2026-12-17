"""Result-set comparison for execution accuracy.

A prediction is correct when the rows it returns are the rows the gold query returns:

  * column names are ignored, and the prediction may carry extra columns (a label or a total next
    to the requested figure), as long as every gold column is present;
  * row order matters only when the question asks for an order;
  * numbers match if they agree to 2 decimals, or if the prediction is the gold value rounded to
    0 or 1 decimals and is within 0.5 percent of it (so 89.12 matches 89.1, but 12.4 does not match 12);
  * text is compared without regard to case or surrounding spaces.

Row counts must be equal, so returning the whole ranking when one row was asked for is a miss.
"""
from __future__ import annotations

from itertools import permutations
from numbers import Number


def _num(v):
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, Number):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.replace(",", ""))
        except ValueError:
            return None
    return None


def cells_equal(gold, pred) -> bool:
    if gold is None or pred is None:
        return gold is None and pred is None
    g, p = _num(gold), _num(pred)
    if g is not None and p is not None:
        diff = abs(g - p)
        if diff <= 0.005 + 1e-9:
            return True
        for decimals in (0, 1):
            is_rounded = abs(p - round(p, decimals)) < 1e-9
            if is_rounded and diff <= 0.5 * 10 ** -decimals + 1e-9 and diff <= 0.005 * abs(g):
                return True
        return False
    if (g is None) != (p is None):
        return False
    return str(gold).strip().lower() == str(pred).strip().lower()


def _rows_equal(gold_rows, pred_rows, ordered: bool) -> bool:
    if len(gold_rows) != len(pred_rows):
        return False
    row_eq = lambda a, b: all(cells_equal(x, y) for x, y in zip(a, b))
    if ordered:
        return all(row_eq(a, b) for a, b in zip(gold_rows, pred_rows))
    unused = list(pred_rows)
    for g in gold_rows:
        for i, p in enumerate(unused):
            if row_eq(g, p):
                del unused[i]
                break
        else:
            return False
    return True


def results_match(gold_rows: list[list], pred_rows: list[list], ordered: bool = False) -> bool:
    if len(gold_rows) != len(pred_rows):
        return False
    if not gold_rows:
        return True
    n_gold, n_pred = len(gold_rows[0]), len(pred_rows[0]) if pred_rows[0] is not None else 0
    if n_pred < n_gold:
        return False
    # For each gold column, the prediction columns that hold the same values.
    candidates = []
    for j in range(n_gold):
        gold_col = [[r[j]] for r in gold_rows]
        cols = [k for k in range(n_pred) if _rows_equal(gold_col, [[r[k]] for r in pred_rows], ordered)]
        if not cols:
            return False
        candidates.append(cols)
    # Try each assignment of gold columns to distinct prediction columns.
    for mapping in permutations(range(n_pred), n_gold):
        if all(mapping[j] in candidates[j] for j in range(n_gold)):
            projected = [[row[k] for k in mapping] for row in pred_rows]
            if _rows_equal(gold_rows, projected, ordered):
                return True
    return False
