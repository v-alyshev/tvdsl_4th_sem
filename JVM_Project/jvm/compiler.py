"""ЭТАП 23 [JVM]. Сборка конвейера: текст .funny -> байты .class.

    analyze(text, mutable_params=False)     HW1–HW3 + ЭТАП 19: разбор, имена, типы, параметры read-only
    backend_check(program)                  ЭТАП 23.1: что этот бэкенд умеет (int, bool, int[])
    jvm.lowering.lower_program              ЭТАП 20: TAC-IR с функциональными массивами
    hw4.optimize.optimize_program           HW4: свёртка/распространение констант, алгебра, CSE, DCE
    jvm.codegen.generate_module             ЭТАП 21–22: .class

Все ошибки — в одном формате с HW3:  error[E301]: type string is not supported ... at 3:9
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import ftypes as T
import funny_ast as A
from hw4.ir import ModuleIR
from hw4.optimize import OptimizationOptions, optimize_program
from jvm.codegen import CodegenError, generate_module, split_tuple
from jvm.lowering import lower_program
from lexer import Diagnostic
from semantic import analyze, walk

ALL_OPT = OptimizationOptions(const_prop=True, algebra=True, dce=True, cse=True)
NO_OPT = OptimizationOptions()
SUPPORTED = {"int", "bool", "array<int>"}
JAVA_KEYWORDS = set("""abstract assert boolean break byte case catch char class const continue default do
double else enum extends final finally float for goto if implements import instanceof int interface long
native new package private protected public return short static strictfp super switch synchronized this
throw throws transient try void volatile while true false null var record yield""".split())


@dataclass
class CompileResult:
    class_name: str
    diagnostics: List[Diagnostic] = field(default_factory=list)
    classes: Dict[str, bytes] = field(default_factory=dict)
    ir_before: Optional[ModuleIR] = None
    ir_after: Optional[ModuleIR] = None
    program: Optional[A.Program] = None

    @property
    def errors(self) -> List[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors and bool(self.classes)


def class_name_for(path) -> str:
    """growarray.funny -> growarray; my-prog.funny -> my_prog; 1st.funny -> _1st."""
    name = re.sub(r"[^A-Za-z0-9_$]", "_", Path(path).stem) or "Module"
    if name[0].isdigit() or name in JAVA_KEYWORDS:
        name = "_" + name
    return name


def _show(ty) -> str:
    return T.show(T.zonk(ty))


# ЭТАП 23.1. Ограничения бэкенда. Семантика HW3 разрешает string и массивы массивов,
# а ABI задания — только int и ImmutableIntArray (+ bool как бонус). Ошибка с позицией —
# на первом месте, где такой тип встретился в функции.
def backend_check(program: A.Program, tuple_abi: str) -> List[Diagnostic]:
    out: List[Diagnostic] = []

    def bad(ty: str):
        if ty.startswith("("):                                 # кортеж результатов
            for it in split_tuple(ty):
                if it not in SUPPORTED:
                    return f"type {it} is not supported by the JVM backend"
                if it == "array<int>" and tuple_abi == "int":
                    return ("an int[] tuple cannot hold an array result",
                            "compile with --tuple-abi record (bonus ABI) or return the array alone")
            return None
        if ty not in SUPPORTED:
            return f"type {ty} is not supported by the JVM backend"
        return None

    for f in program.functions:
        reported = set()

        def report(ty_str: str, pos):
            if ty_str in reported:
                return
            problem = bad(ty_str)
            if problem is None:
                return
            reported.add(ty_str)
            msg, note = problem if isinstance(problem, tuple) else (problem, "supported: int, bool, int[]")
            out.append(Diagnostic(pos[0], pos[1], msg, note, "E301", "error"))

        if getattr(f, "ty", None) is not None:
            ppos = getattr(f, "param_pos", None) or [f.pos] * len(f.params)
            for t, pos in zip(f.ty.params, ppos):
                report(_show(t), pos)
            report(_show(f.ty.ret), getattr(f, "returns_pos", f.pos))
        for n in walk([f.requires, f.ensures, f.body]):
            ty = getattr(n, "ty", None)
            if ty is not None and not isinstance(T.prune(ty), T.ErrorT):
                report(_show(ty), n.pos)
            # литерал вне int32; 2147483648 допустим только как -2147483648
            if isinstance(n, A.UnaryOp) and n.op == "-" and isinstance(n.operand, A.Int) \
                    and n.operand.value == 2 ** 31:
                n.operand.int_min_ok = True
            if isinstance(n, A.Int) and n.value > 2 ** 31 - 1 and not getattr(n, "int_min_ok", False):
                out.append(Diagnostic(n.pos[0], n.pos[1], f"integer literal {n.value} does not fit in JVM int",
                                      "int is 32-bit: -2147483648 .. 2147483647", "E303", "error"))
    return out


def compile_source(text: str, class_name: str = "Main", *, source_file: str = None,
                   runtime_checks: bool = False, tuple_abi: str = "int",
                   options: OptimizationOptions = ALL_OPT) -> CompileResult:
    res = CompileResult(class_name)
    analysis = analyze(text, mutable_params=False)
    res.program = analysis.program
    # W304 «read before assigned» не нужно: в JVM-бэкенде у результатов и var x: T; есть
    # значение по умолчанию (0, false, пустой массив) — ЭТАП 20.2.
    res.diagnostics = [d for d in analysis.diagnostics if d.code != "W304"]
    if not analysis.ok:
        return res
    errs = backend_check(analysis.program, tuple_abi)
    if errs:
        res.diagnostics = sorted(res.diagnostics + errs, key=lambda d: (d.line, d.col))
        return res
    result_names = {f.name: f.all_returns for f in analysis.program.functions}
    try:
        res.ir_before = lower_program(analysis.program, runtime_checks=runtime_checks)
        res.ir_after = optimize_program(res.ir_before, options)
        res.classes = generate_module(res.ir_after, class_name, source_file=source_file,
                                      runtime_checks=runtime_checks, tuple_abi=tuple_abi,
                                      result_names=result_names)
    except (CodegenError, ValueError) as exc:          # страховка: ошибка, а не трассировка
        pos = getattr(exc, "pos", None) or (1, 1)
        res.diagnostics.append(Diagnostic(pos[0], pos[1], str(exc), "", "E302", "error"))
    return res


def compile_file(path, out_dir, **kwargs) -> CompileResult:
    path = Path(path)
    name = kwargs.pop("class_name", None) or class_name_for(path)
    res = compile_source(path.read_text(encoding="utf-8"), name, source_file=path.name, **kwargs)
    if res.ok:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        for cls, data in res.classes.items():
            (out / f"{cls}.class").write_bytes(data)
    return res
