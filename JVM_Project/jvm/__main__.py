"""ЭТАП 23.2 [JVM]. funnyc — компилятор Funny в JVM и запуск результата.

    python3 -m jvm build prog.funny [-o out] [--runtime-asserts] [--tuple-abi int|record] [-O0]
    python3 -m jvm run   prog.funny FUNCTION [ARG ...]          собрать и вызвать на JVM
    python3 -m jvm check prog.funny                              только диагностика
    python3 -m jvm ir    prog.funny [-O0]                        TAC до/после оптимизаций
    python3 -m jvm javap prog.funny                              дизассемблер (javap -c)
    python3 -m jvm verify a.funny b.funny ...                    бонус: VC (wp) -> SMT-LIB -> z3

Аргументы run: 5, -3, true, "[1, 2, 3]". Скрипт ./funnyc в корне проекта — то же самое.
Коды выхода: 0 — успех; 1 — ошибки компиляции; 3 — исключение в программе (JVM); 2 — прочее.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

from hw4.optimize import OptimizationOptions  # noqa: E402
from jvm.compiler import ALL_OPT, NO_OPT, class_name_for, compile_file, compile_source  # noqa: E402

RUNTIME_JAR = HERE / "runtime" / "funny-runtime.jar"
RUNNER_SRC = HERE / "runtime" / "FunnyRun.java"
RUNNER_DIR = HERE / "runtime" / "classes"
SEP = ";" if sys.platform.startswith("win") else ":"


def java_noise(line: str) -> bool:
    """Строки окружения JVM (Picked up JAVA_TOOL_OPTIONS ...) — не вывод программы."""
    return line.startswith("Picked up ") or "obsolete" in line or "-Xlint:-options" in line


def clean(text: str) -> str:
    return "\n".join(l for l in text.splitlines() if not java_noise(l))


def ensure_runner() -> Path:
    """FunnyRun.class лежит в jvm/runtime/classes; если его нет или исходник новее — javac."""
    cls = RUNNER_DIR / "FunnyRun.class"
    if cls.exists() and cls.stat().st_mtime >= RUNNER_SRC.stat().st_mtime:
        return RUNNER_DIR
    javac = shutil.which("javac")
    if javac is None:
        raise SystemExit("error: FunnyRun.class is missing and javac is not installed")
    RUNNER_DIR.mkdir(parents=True, exist_ok=True)
    p = subprocess.run([javac, "--release", "8", "-cp", str(RUNTIME_JAR), "-d", str(RUNNER_DIR),
                        str(RUNNER_SRC)], capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("error: cannot compile FunnyRun.java\n" + clean(p.stderr))
    return RUNNER_DIR


def run_class(out_dir: Path, class_name: str, function: str, args, timeout: float = 30.0):
    """Запуск на JVM: (код выхода, строка результата без префикса, stderr)."""
    java = shutil.which("java")
    if java is None:
        raise SystemExit("error: java is not installed")
    cp = SEP.join([str(out_dir), str(RUNTIME_JAR), str(ensure_runner())])
    p = subprocess.run([java, "-cp", cp, "FunnyRun", class_name, function, *map(str, args)],
                       capture_output=True, text=True, timeout=timeout)
    return p.returncode, clean(p.stdout).strip(), clean(p.stderr).strip()


def options_from(args) -> OptimizationOptions:
    return NO_OPT if args.O0 else ALL_OPT


def print_diagnostics(res, codes=True) -> None:
    for d in res.diagnostics:
        if d.severity == "error" or res.errors:
            print(d.with_code() if codes else str(d), file=sys.stderr)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="funnyc", description="Funny -> JVM .class compiler")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("source", type=Path, help="file .funny")
        p.add_argument("--class-name", help="JVM class name (default: file name)")
        p.add_argument("--runtime-asserts", action="store_true",
                       help="check requires/ensures/invariant/assert/assume at run time (bonus)")
        p.add_argument("--tuple-abi", choices=("int", "record"), default="int",
                       help="multiple results: int[] (default) or generated record class (bonus)")
        p.add_argument("-O0", action="store_true", help="disable IR optimizations")

    p_build = sub.add_parser("build", help="compile to .class")
    common(p_build)
    p_build.add_argument("-o", "--out", type=Path, default=Path("out"))
    p_build.add_argument("--dump-ir", action="store_true", help="also write <Class>.ir.txt (before/after)")

    p_run = sub.add_parser("run", help="compile and call a function on the JVM")
    common(p_run)
    p_run.add_argument("function")
    p_run.add_argument("args", nargs="*")
    p_run.add_argument("-o", "--out", type=Path, default=None, help="keep .class here (default: temp dir)")

    p_check = sub.add_parser("check", help="diagnostics only")
    common(p_check)
    p_ir = sub.add_parser("ir", help="print TAC before/after optimization")
    common(p_ir)
    p_javap = sub.add_parser("javap", help="compile and disassemble with javap -c")
    common(p_javap)

    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "verify":                   # бонус VC/SMT: jvm/verify.py
        from jvm.verify import main as verify_main
        return verify_main(argv[1:])
    sub.add_parser("verify", help="VC (wp) -> SMT-LIB -> z3 for several files (bonus)")
    args = ap.parse_args(argv)
    kw = dict(runtime_checks=args.runtime_asserts, tuple_abi=args.tuple_abi, options=options_from(args))
    try:
        text = args.source.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    name = args.class_name or class_name_for(args.source)

    if args.cmd in ("check", "ir"):
        res = compile_source(text, name, source_file=args.source.name, **kw)
        print_diagnostics(res)
        if not res.ok:
            return 1
        if args.cmd == "ir":
            print("=== TAC before optimization ===")
            print(res.ir_before.text())
            print("=== TAC after optimization ===")
            print(res.ir_after.text())
        else:
            print(f"OK: {len(res.program.functions)} function(s), class {name}")
        return 0

    if args.cmd == "build":
        res = compile_file(args.source, args.out, class_name=name, **kw)
        print_diagnostics(res)
        if not res.ok:
            return 1
        for cls in res.classes:
            print(f"wrote {args.out / (cls + '.class')}")
        if args.dump_ir:
            ir = args.out / f"{name}.ir.txt"
            ir.write_text("=== before ===\n" + res.ir_before.text() + "\n=== after ===\n" + res.ir_after.text(),
                          encoding="utf-8")
            print(f"wrote {ir}")
        print(f'run: java -cp "{args.out}{SEP}{RUNTIME_JAR}" ...   (or: python3 -m jvm run {args.source} FUNCTION ARGS)')
        return 0

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(getattr(args, "out", None) or tmp)
        res = compile_file(args.source, out, class_name=name, **kw)
        print_diagnostics(res)
        if not res.ok:
            return 1
        if args.cmd == "javap":
            javap = shutil.which("javap")
            if javap is None:
                print("error: javap is not installed", file=sys.stderr)
                return 2
            for cls in res.classes:
                p = subprocess.run([javap, "-c", "-p", "-cp", str(out), cls], capture_output=True, text=True)
                print(clean(p.stdout))
            return 0
        code, line, err = run_class(out, name, args.function, args.args)
        shown = f"{args.function}({', '.join(args.args)})"
        if code == 0 and line.startswith("OK "):
            print(f"{shown} = {line[3:]}")
            return 0
        if code == 3 and line.startswith("EXCEPTION "):
            print(f"{shown} threw {line[len('EXCEPTION '):]}")
            return 3
        print(line, file=sys.stderr)
        print(err, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
