"""Is what was printed equal to the expression, with no brackets left?"""

from pathlib import Path

from sympy import SympifyError, simplify, sympify

given = Path("/data/input").read_text().strip()
printed = Path("/data/output/stdout").read_text(errors="replace").strip()
try:
    right = 0 < len(printed) < 200 and set(printed) <= set("x0123456789+-* ") and simplify(sympify(given) - sympify(printed)) == 0
except (SympifyError, SyntaxError, TypeError):
    right = False
Path("/box/out/verdict").write_text("accepted\n" if right else "wrong_answer\n")
Path("/box/out/score").write_text("1\n" if right else "0\n")
