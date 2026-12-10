#!/usr/bin/env python3
"""Эталонный тест VC-генератора: ручные обязательства из REPORT.md против автоматических.

Слайд «Связь с проектом»: генератор на тех же процедурах обязан воспроизводить те же
обязательства; расхождение - баг генератора. Ручные VC ниже переписаны из таблиц отчёта
(разделы 2-5) в синтаксисе Funny. Для каждой пары проверяется, что их число совпадает
и что формулы эквивалентны: z3 доказывает  ручная <==> автоматическая.
Текстового совпадения не требуется: генератор не раскрывает скобки и не сокращает дубли.

Запуск (из lab6/):  python3 test_vcgen.py
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True

from vcgen import (BinaryOp, SpecParser, function_vcs, load, prove, var_types,  # noqa: E402
                   z3)

I_SUM = "0 <= i and i <= n and 2 * s == i * (i + 1)"
L = "(forall k: 0 <= k and k < {j} ==> {m} <= a[k])"
E = "(exists k: 0 <= k and k < {j} and {m} == a[k])"
N = "length(a)"
I_MIN = f"1 <= i and i <= {N} and " + L.format(j="i", m="m") + " and " + E.format(j="i", m="m")
I_MUL = "y >= 0 and r + x * y == a * b"
D = "y - y / 2 * 2"

# ЭТАП 10. Ручные обязательства из отчёта (по порядку: VC1 - главное, затем VC цикла)
MANUAL = {
    "clamp": [  # раздел 2: три леммы следствия = три конъюнкта
        "lo <= hi ==> (x < lo ==> (x < lo or x > hi or lo == x) and (x <= hi or lo == hi))"
        " and (x >= lo and x > hi ==> (x < lo or x > hi or hi == x) and (x >= lo or hi == lo))"
        " and (x >= lo and x <= hi ==> (x >= lo or x == lo) and (x <= hi or x == hi))",
    ],
    "sum_to": [  # раздел 3
        "n >= 0 ==> 0 <= n",
        f"{I_SUM} and i < n ==> 0 <= i + 1 and i + 1 <= n and 2 * (s + i + 1) == (i + 1) * (i + 2)",
        f"{I_SUM} and not (i < n) ==> 2 * s == n * (n + 1)",
        f"{I_SUM} and i < n ==> n - i >= 0",
        f"{I_SUM} and i < n and V0 == n - i ==> n - (i + 1) < V0",
    ],
    "min_arr": [  # раздел 4
        f"{N} > 0 ==> 0 < {N} and 1 <= {N} and " + L.format(j="1", m="a[0]") + " and " + E.format(j="1", m="a[0]"),
        f"{I_MIN} and i < {N} ==> 0 <= i and i < {N}"
        f" and (a[i] < m ==> 1 <= i + 1 and i + 1 <= {N} and " + L.format(j="i + 1", m="a[i]")
        + " and " + E.format(j="i + 1", m="a[i]") + ")"
        f" and (a[i] >= m ==> 1 <= i + 1 and i + 1 <= {N} and " + L.format(j="i + 1", m="m")
        + " and " + E.format(j="i + 1", m="m") + ")",
        f"{I_MIN} and not (i < {N}) ==> " + L.format(j=N, m="m") + " and " + E.format(j=N, m="m"),
        f"{I_MIN} and i < {N} ==> {N} - i >= 0",
        f"{I_MIN} and i < {N} and V0 == {N} - i ==> 0 <= i and i < {N} and {N} - (i + 1) < V0",
    ],
    "mul": [  # раздел 5: h = y / 2, d = y - y / 2 * 2
        "b >= 0 ==> b >= 0",
        f"{I_MUL} and y > 0 ==> ({D} == 1 ==> y / 2 >= 0 and r + x + 2 * x * (y / 2) == a * b)"
        f" and ({D} != 1 ==> y / 2 >= 0 and r + 2 * x * (y / 2) == a * b)",
        f"{I_MUL} and not (y > 0) ==> r == a * b",
        f"{I_MUL} and y > 0 ==> y >= 0",
        f"{I_MUL} and y > 0 and V0 == y ==> y / 2 < V0",
    ],
}


# ЗАЩИТА_HW6_В25_ЭТАЛОН: Ручные VC из отчёта == VC генератора (эквивалентность через z3).
def main() -> int:
    if z3 is None:
        print("z3 не установлен (pip install z3-solver): эквивалентность не проверить")
        return 2
    analysis, ann = load(HERE / "programs.funny")
    errors = 0
    for f in analysis.program.functions:
        auto = function_vcs(f, ann).vcs
        manual = [SpecParser(text).parse() for text in MANUAL[f.name]]
        if len(auto) != len(manual):
            print(f"{f.name}: РАСХОЖДЕНИЕ - генератор выдал {len(auto)} VC, в отчёте {len(manual)}")
            errors += 1
            continue
        types = var_types(f)
        for i, (vc, ref) in enumerate(zip(auto, manual), start=1):
            same = BinaryOp("and", BinaryOp("==>", vc.formula, ref), BinaryOp("==>", ref, vc.formula))
            verdict, info = prove(same, types)
            ok = verdict == "ДОКАЗАНО"
            errors += not ok
            status = "совпадает" if ok else f"РАСХОЖДЕНИЕ ({verdict}{': ' + info if info else ''})"
            print(f"{f.name:<8} VC{i} [{vc.name}]: {status}")
    print(f"Итог: {'все обязательства генератора совпали с ручными' if errors == 0 else f'расхождений: {errors}'}")
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
