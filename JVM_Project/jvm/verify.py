"""Бонус «VC/wp + SMT» (ЭТАП 25 [JVM]): условия корректности -> SMT-LIB -> z3.

Генератор VC — из лабораторной №6 (lab6/vcgen.py: wp по AST, кванторы //@, варианты циклов).
Здесь к нему добавлено то, что требует финальный проект:
  25.1. каждое VC записывается в файл SMT-LIB 2 (<out>/<программа>/<функция>_vcN.smt2):
        (declare-const ...) (assert (not VC)) (check-sat) (get-model);
  25.2. файл решает внешний z3 (z3 -smt2 file): unsat -> VC доказано,
        sat -> контрпример (модель), unknown -> не решено;
  25.3. массовая проверка нескольких программ с итоговой таблицей:
        python3 -m jvm.verify lab6/programs.funny lab6/examples/bad.funny jvm/examples/contracts.funny
Функции с конструкциями, которых нет в VC-генераторе (вызовы функций, кортежи), пропускаются
с пояснением: wp для вызова требует контракта вызываемой функции (модульная верификация).
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

import funny_ast as A  # noqa: E402
from semantic import walk  # noqa: E402


def _vcgen():
    if "vcgen" in sys.modules:
        return sys.modules["vcgen"]
    spec = importlib.util.spec_from_file_location("vcgen", ROOT / "lab6" / "vcgen.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["vcgen"] = mod
    spec.loader.exec_module(mod)
    return mod


def unsupported(f: A.Function):
    """Почему VC-генератор lab6 не может обработать функцию (или None)."""
    if f.returns_rest:
        return "несколько результатов (кортеж)"
    for n in walk(f.body):
        if isinstance(n, A.TupleAssign):
            return "кортежное присваивание"
        if isinstance(n, A.Call) and n.name != "length":
            return f"вызов функции {n.name}(...)"
    return None


def smt_for(vc, formula, types):
    """25.1. VC -> текст SMT-LIB 2: ищем модель для not VC."""
    vg = _vcgen()
    z3 = vg.z3
    names = vg.free_vars(formula)
    env, lengths = {}, {}
    for n in names:
        if types.get(n) == "array":
            env[n] = z3.Array(n, z3.IntSort(), z3.IntSort())
            lengths[n] = z3.Int(f"length({n})")
        elif types.get(n) == "bool":
            env[n] = z3.Bool(n)
        else:
            env[n] = z3.Int(n)
    s = z3.Solver()
    for ln in lengths.values():
        s.add(ln >= 0)
    s.add(z3.Not(vg.to_z3(formula, env, lengths)))
    head = (f"; VC: {vc.name}\n; правило: {vc.rule}\n; формула: {vg.show(formula)}\n"
            f"; unsat -> VC доказано, sat -> модель = контрпример\n(set-option :produce-models true)\n")
    return head + s.to_smt2() + "(get-model)\n"


def run_z3(path: Path, timeout_s: int = 20):
    """25.2. Внешний z3 по файлу. Возвращает (sat|unsat|unknown, текст модели)."""
    exe = shutil.which("z3")
    if exe is None:                                   # нет бинарника — тот же файл через z3py
        z3 = _vcgen().z3
        s = z3.Solver()
        s.from_string(path.read_text(encoding="utf-8").replace("(get-model)", ""))
        r = s.check()
        return str(r), (str(s.model()) if r == z3.sat else "")
    p = subprocess.run([exe, "-smt2", f"-T:{timeout_s}", str(path)], capture_output=True, text=True)
    out = p.stdout.strip().splitlines()
    status = out[0].strip() if out else "unknown"
    model = "\n".join(out[1:]) if status == "sat" else ""
    return status, model


def compact_model(model: str) -> str:
    """(define-fun x () Int (- 1)) -> x = -1 (только скаляры; массивы см. в .smt2/выводе z3)."""
    parts = []
    for name, value in re.findall(r"\(define-fun \|?([^\s|]+)\|? \(\) (?:Int|Bool)\s+([^()\s]+|\(- \d+\))\)", model):
        value = value.replace("(- ", "-").rstrip(")") if value.startswith("(-") else value
        parts.append(f"{name} = {value}")
    return ", ".join(parts)


def verify_file(path: Path, out_dir: Path, verbose: bool = False):
    vg = _vcgen()
    analysis, ann = vg.load(path)
    rows = []
    if not analysis.ok:
        for d in analysis.errors:
            print(f"  {d}")
        return [(path.name, "-", "-", "ошибка компиляции", "")]
    target = out_dir / path.stem
    target.mkdir(parents=True, exist_ok=True)
    for f in analysis.program.functions:
        why = unsupported(f)
        if why:
            rows.append((path.name, f.name, "-", "пропущено", why))
            continue
        gen = vg.function_vcs(f, ann)
        types = vg.var_types(f)
        for i, vc in enumerate(gen.vcs, start=1):
            smt = target / f"{f.name}_vc{i}.smt2"
            smt.write_text(smt_for(vc, vc.formula, types), encoding="utf-8")
            status, model = run_z3(smt)
            verdict = {"unsat": "доказано", "sat": "КОНТРПРИМЕР", "unknown": "не решено"}.get(status, status)
            detail = ""
            if status == "sat":
                _, pretty = vg.prove(vc.formula, types)          # читаемая модель (массивы)
                detail = pretty or compact_model(model)
            rows.append((path.name, f.name, f"VC{i} {vc.name}", verdict, detail))
            if verbose:
                print(f"  {f.name} VC{i}: {vg.show(vc.formula)}")
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="VC (wp) -> SMT-LIB -> z3, массовая проверка программ Funny")
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, default=Path("out/smt"), help="куда писать .smt2")
    ap.add_argument("-v", "--verbose", action="store_true", help="печатать формулы VC")
    args = ap.parse_args(argv)
    if _vcgen().z3 is None:
        print("error: нужен z3 (pip install z3-solver)", file=sys.stderr)
        return 2
    total = {"доказано": 0, "КОНТРПРИМЕР": 0, "не решено": 0, "пропущено": 0}
    for path in args.files:
        if not path.is_file():
            print(f"error: файл не найден: {path}", file=sys.stderr)
            return 2
        print(f"=== {path} ===")
        for prog, fn, vc, verdict, detail in verify_file(path, args.out, args.verbose):
            total[verdict] = total.get(verdict, 0) + 1
            print(f"  {fn:14} {vc:42} {verdict}" + (f": {detail}" if detail else ""))
    print(f"\nИтог: доказано {total['доказано']}, контрпримеров {total['КОНТРПРИМЕР']}, "
          f"не решено {total['не решено']}, пропущено {total['пропущено']}; SMT-LIB: {args.out}/")
    return 0 if total["КОНТРПРИМЕР"] == 0 and total["не решено"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
