"""ЭТАП 24 [JVM]. Тесты компилятора Funny -> JVM.

    python3 -m unittest jvm.tests.test_jvm -v        (из каталога JVM_Project)
    python3 jvm/run_tests.py                         то же + снапшоты негативных тестов

Группы (поиск: «ТЕСТ JVM»):
  1. ТЕСТ JVM: ЭТАЛОН       — корректные программы: результат на JVM == эталон из таблицы CASES
                              (и == интерпретатору IR из HW4 на тех же входах);
  2. ТЕСТ JVM: ИСКЛЮЧЕНИЯ   — деление на 0, чтение за границей, запись по отрицательному индексу;
  3. ТЕСТ JVM: ДИФФ         — случайные входы: JVM (-O0 и с оптимизациями) == интерпретатор IR;
  4. ТЕСТ JVM: ABI          — один public final класс, public static методы с именами функций,
                              дескрипторы I / Z / LImmutableIntArray; / [I; record-класс (бонус);
  5. ТЕСТ JVM: КОНТРАКТЫ    — --runtime-asserts: нарушение -> AssertionError, без флага — нет;
  6. ТЕСТ JVM: СИНТАКСИС    — новые конструкции: токены, AST, обессахаривание a[i] = v;
  7. ТЕСТ JVM: НЕГАТИВНЫЕ   — синтаксис / типы / параметры / кортежи / бэкенд: эталоны .err;
  8. ТЕСТ JVM: VC/SMT       — бонус: верные программы -> unsat, ошибочные аннотации -> sat + модель.
"""
from __future__ import annotations

import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hw4.interpreter import Interpreter  # noqa: E402
from jvm.__main__ import RUNTIME_JAR, SEP, clean, ensure_runner  # noqa: E402
from jvm.compiler import ALL_OPT, NO_OPT, compile_file, compile_source  # noqa: E402
from main import parse  # noqa: E402
from funny_ast import desugar, to_sexp  # noqa: E402
from lexer import Lexer  # noqa: E402

EXAMPLES = ROOT / "jvm" / "examples"
TESTS = ROOT / "jvm" / "tests"
HAVE_JAVA = shutil.which("java") is not None

# Эталоны: (файл, функция, аргументы, ожидаемый вывод раннера). Вывод — как печатает FunnyRun:
# OK 17 | OK true | OK [42, 0, 0, 17] | OK (3, 1) | EXCEPTION java.lang.ArithmeticException
CASES = [
    # пример из задания
    ("growarray", "growarray", [], "OK [42, 0, 0, 17]"),
    ("growarray", "check_growarray", [], "OK true"),
    ("arrays", "inferred_empty", [0], "OK 0"),
    ("arrays", "inferred_empty", [7], "OK 3"),
    # арифметика
    ("arith", "calc", [10, 4], "OK 16"),
    ("arith", "calc", [-5, 7], "OK 13"),
    ("arith", "div", [7, 2], "OK 3"),
    ("arith", "div", [-7, 2], "OK -3"),
    ("arith", "div", [7, -2], "OK -3"),
    ("arith", "div", [-2147483648, -1], "OK -2147483648"),
    ("arith", "neg_div", [], "OK -3"),
    ("arith", "overflow", [], "OK -2147483648"),
    ("arith", "consts", [], "OK 0"),
    # if / while / рекурсия
    ("control", "max", [3, 9], "OK 9"),
    ("control", "max", [9, 3], "OK 9"),
    ("control", "sign", [-4], "OK -1"),
    ("control", "sign", [0], "OK 0"),
    ("control", "sign", [5], "OK 1"),
    ("control", "sum_to", [10], "OK 55"),
    ("control", "sum_to", [0], "OK 0"),
    ("control", "gcd", [84, 36], "OK 12"),
    ("control", "fact", [10], "OK 3628800"),
    ("control", "fib", [15], "OK 610"),
    ("control", "safe_ratio_positive", [6, 0], "OK false"),
    ("control", "safe_ratio_positive", [6, 3], "OK true"),
    ("control", "is_even", [10], "OK true"),
    ("control", "is_odd", [7], "OK true"),
    # массивы
    ("arrays", "copy_demo", ["[1, 2, 3]"], "OK [99, 2, 3]"),
    ("arrays", "copy_keeps_original", [], "OK true"),
    ("arrays", "squares", [5], "OK [0, 1, 4, 9, 16]"),
    ("arrays", "squares", [0], "OK []"),
    ("arrays", "sum", ["[4, 5, 6]"], "OK 15"),
    ("arrays", "sum", ["[]"], "OK 0"),
    ("arrays", "reverse", ["[1, 2, 3, 4]"], "OK [4, 3, 2, 1]"),
    ("arrays", "min_arr", ["[5, -2, 7]"], "OK -2"),
    ("arrays", "literal", [], "OK [5, 12, 7]"),
    ("arrays", "get", ["[1, 2, 3]", 2], "OK 3"),
    ("arrays", "put", ["[1, 2]", 4, 9], "OK [1, 2, 0, 0, 9]"),
    ("arrays", "put", ["[]", 0, 7], "OK [7]"),
    ("arrays", "empty_len", [], "OK 0"),
    # многозначный возврат (int[])
    ("tuples", "divmod", [17, 5], "OK (3, 2)"),
    ("tuples", "minmax", ["[3, -1, 8, 0]"], "OK (-1, 8)"),
    ("tuples", "swap3", [1, 2, 3], "OK (3, 1, 2)"),
    ("tuples", "use_divmod", [47], "OK 407"),
    ("tuples", "spread", ["[3, -1, 8, 0]"], "OK 9"),
    ("tuples", "digits_sum", [12345], "OK 15"),
    # bool (бонус: расширение типов)
    ("bools", "xor", ["true", "false"], "OK true"),
    ("bools", "xor", ["true", "true"], "OK false"),
    ("bools", "count_true", ["true", "false", "true"], "OK 2"),
    ("bools", "all_positive", ["[1, 2, 3]"], "OK true"),
    ("bools", "all_positive", ["[1, -2, 3]"], "OK false"),
    # контракты без флага: на выполнение не влияют
    ("contracts", "isqrt", [17], "OK 4"),
    ("contracts", "bad_abs", [-5], "OK -5"),
    ("contracts", "assert_demo", [13], "OK 14"),
]

# ТЕСТ JVM: ИСКЛЮЧЕНИЯ (проверки времени выполнения JVM)
EXCEPTIONS = [
    ("arith", "div", [1, 0], "EXCEPTION java.lang.ArithmeticException"),
    ("tuples", "divmod", [1, 0], "EXCEPTION java.lang.ArithmeticException"),
    ("arrays", "get", ["[1, 2, 3]", 3], "EXCEPTION java.lang.ArrayIndexOutOfBoundsException"),
    ("arrays", "get", ["[1, 2, 3]", -1], "EXCEPTION java.lang.ArrayIndexOutOfBoundsException"),
    ("arrays", "get", ["[]", 0], "EXCEPTION java.lang.ArrayIndexOutOfBoundsException"),
    ("arrays", "put", ["[1, 2]", -1, 5], "EXCEPTION java.lang.ArrayIndexOutOfBoundsException"),
    ("arrays", "min_arr", ["[]"], "EXCEPTION java.lang.ArrayIndexOutOfBoundsException"),
    ("control", "fact", [100000], "EXCEPTION java.lang.StackOverflowError"),
]

# ТЕСТ JVM: КОНТРАКТЫ (с --runtime-asserts)
CHECKED = [
    ("contracts", "isqrt", [17], "OK 4"),
    ("contracts", "isqrt", [-1], "EXCEPTION java.lang.AssertionError: Funny requires violated in isqrt at 3:12"),
    ("contracts", "bad_abs", [5], "OK 5"),
    ("contracts", "bad_abs", [-5], "EXCEPTION java.lang.AssertionError: Funny ensures violated in bad_abs at 14:11"),
    ("contracts", "checked_div", [7, 2], "OK 3"),
    ("contracts", "checked_div", [7, 0], "EXCEPTION java.lang.AssertionError: Funny assume violated in checked_div at 20:5"),
    ("contracts", "assert_demo", [12], "OK 13"),
    ("contracts", "assert_demo", [13], "EXCEPTION java.lang.AssertionError: Funny assert violated in assert_demo at 26:5"),
    ("arrays", "min_arr", ["[]"], "EXCEPTION java.lang.AssertionError: Funny requires violated in min_arr at 40:12"),
]

# Бонус: record-ABI
RECORDS = [
    ("records", "split_sum", ["[1, 2, 3, 4]"], "OK (evens=[2, 4], total=10)"),
    ("records", "stats", ["[1, 2, 3, 4]"], "OK (n=4, s=10, avg=2)"),
    ("records", "evens_count", ["[2, 4, 5, 6]"], "OK 3"),
    ("tuples", "divmod", [17, 5], "OK (q=3, r=2)"),
    ("tuples", "use_divmod", [47], "OK 407"),
    ("tuples", "digits_sum", [909], "OK 18"),
]


def build(stem: str, out: Path, **kw):
    res = compile_file(EXAMPLES / f"{stem}.funny", out, **kw)
    if not res.ok:
        raise AssertionError(f"{stem}: " + "; ".join(map(str, res.errors)))
    return res


def run_batch(out: Path, calls):
    """Одна JVM на все вызовы: FunnyRun --batch. calls: [(класс, функция, [аргументы])]."""
    cp = SEP.join([str(out), str(RUNTIME_JAR), str(ensure_runner())])
    lines = "\n".join("\t".join([c, f, *map(str, a)]) for c, f, a in calls) + "\n"
    p = subprocess.run(["java", "-Xss512k", "-cp", cp, "FunnyRun", "--batch"], input=lines,
                       capture_output=True, text=True, timeout=300)
    out_lines = clean(p.stdout).splitlines()
    if len(out_lines) != len(calls):
        raise AssertionError(f"runner failed: {clean(p.stderr)}\n{p.stdout}")
    return out_lines


# Перевод аргументов и результата интерпретатора IR (HW4) в формат вывода раннера.
def py_arg(a):
    if isinstance(a, int):
        return a
    if a in ("true", "false"):
        return a == "true"
    body = a.strip("[]").strip()
    return [int(x) for x in body.split(",")] if body else []


def show(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(map(show, v)) + "]"
    if isinstance(v, tuple):
        return "(" + ", ".join(map(show, v)) + ")"
    raise TypeError(v)


def interpret(module, function, args) -> str:
    try:
        return "OK " + show(Interpreter(module, call_limit=10 ** 7).run(function, [py_arg(a) for a in args]))
    except ZeroDivisionError:
        return "EXCEPTION java.lang.ArithmeticException"
    except IndexError:
        return "EXCEPTION java.lang.ArrayIndexOutOfBoundsException"
    except (RecursionError, RuntimeError):
        return "EXCEPTION java.lang.StackOverflowError"


def head(line: str) -> str:
    """'EXCEPTION java.lang.ArithmeticException: / by zero' -> без текста сообщения."""
    if line.startswith("EXCEPTION ") and ":" in line[10:]:
        return line[:10] + line[10:].split(":", 1)[0]
    return line


@unittest.skipUnless(HAVE_JAVA, "java is not installed")
class JvmExecution(unittest.TestCase):
    """ТЕСТ JVM: ЭТАЛОН / ИСКЛЮЧЕНИЯ / КОНТРАКТЫ / record-ABI — всё одним запуском JVM на группу."""

    def check_group(self, cases, exact_message=False, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            modules = {stem: build(stem, out, **kw) for stem in {c[0] for c in cases}}
            got = run_batch(out, [(stem, f, args) for stem, f, args, _ in cases])
            for (stem, f, args, expected), line in zip(cases, got):
                with self.subTest(f"{stem}.{f}{tuple(args)}"):
                    self.assertEqual(line if exact_message else head(line), expected)
                    if not kw.get("runtime_checks") and kw.get("tuple_abi", "int") == "int":
                        # тот же результат у интерпретатора IR (до оптимизаций)
                        self.assertEqual(interpret(modules[stem].ir_before, f, args), expected)
        return got

    def test_reference_results(self):
        self.check_group(CASES)

    def test_reference_results_without_optimizations(self):
        self.check_group(CASES, options=NO_OPT)

    def test_runtime_exceptions(self):
        self.check_group(EXCEPTIONS)

    def test_runtime_asserts_flag(self):
        self.check_group(CHECKED, exact_message=True, runtime_checks=True)

    def test_contracts_ignored_without_flag(self):
        cases = [(s, f, a, e) for s, f, a, e in CHECKED if s == "contracts"]
        with tempfile.TemporaryDirectory() as tmp:
            build("contracts", Path(tmp))
            got = run_batch(Path(tmp), [(s, f, a) for s, f, a, _ in cases])
        self.assertFalse(any("AssertionError" in g for g in got), got)

    def test_record_abi(self):
        self.check_group(RECORDS, tuple_abi="record")

    def test_cli_run(self):
        p = subprocess.run([sys.executable, "-m", "jvm", "run", str(EXAMPLES / "growarray.funny"), "growarray"],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), "growarray() = [42, 0, 0, 17]")
        p = subprocess.run([sys.executable, "-m", "jvm", "run", str(EXAMPLES / "arith.funny"), "div", "1", "0"],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(p.returncode, 3)
        self.assertIn("java.lang.ArithmeticException", p.stdout)


@unittest.skipUnless(HAVE_JAVA, "java is not installed")
class Differential(unittest.TestCase):
    """ТЕСТ JVM: ДИФФ. Случайные входы: JVM (-O0 и оптимизированный) == интерпретатор IR."""

    FUNCS = [("arith", "calc", "ii"), ("arith", "div", "ii"), ("control", "max", "ii"),
             ("control", "sign", "i"), ("control", "gcd", "pp"), ("control", "sum_to", "s"),
             ("arrays", "sum", "a"), ("arrays", "reverse", "a"), ("arrays", "get", "ai"),
             ("arrays", "put", "asi"), ("arrays", "squares", "s"), ("tuples", "divmod", "ii"),
             ("tuples", "minmax", "a"), ("tuples", "digits_sum", "s"), ("bools", "xor", "bb"),
             ("bools", "all_positive", "a"), ("control", "safe_ratio_positive", "ii")]

    def test_random_inputs(self):
        rnd = random.Random(2026)

        def gen(kind):
            if kind == "i":
                return rnd.choice([0, 1, -1, 2, 7, -9, 2147483647, -2147483648, rnd.randint(-1000, 1000)])
            if kind == "p":
                return rnd.randint(1, 500)
            if kind == "s":
                return rnd.randint(0, 30)
            if kind == "b":
                return rnd.choice(["true", "false"])
            return "[" + ", ".join(str(rnd.randint(-50, 50)) for _ in range(rnd.randint(0, 6))) + "]"

        calls = [(stem, f, [gen(k) for k in kinds]) for stem, f, kinds in self.FUNCS for _ in range(25)]
        for options in (ALL_OPT, NO_OPT):
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                modules = {stem: build(stem, out, options=options) for stem in {c[0] for c in calls}}
                got = run_batch(out, calls)
            for (stem, f, args), line in zip(calls, got):
                with self.subTest(f"{stem}.{f}{tuple(args)} opt={options.const_prop}"):
                    self.assertEqual(head(line), interpret(modules[stem].ir_before, f, args))


@unittest.skipUnless(shutil.which("javap"), "javap is not installed")
class Abi(unittest.TestCase):
    """ТЕСТ JVM: ABI — форма класса и методов (javap)."""

    def javap(self, out: Path, cls: str) -> str:
        p = subprocess.run(["javap", "-p", "-s", "-cp", str(out), cls], capture_output=True, text=True)
        return clean(p.stdout)

    def test_class_and_methods(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            build("tuples", out)
            build("arrays", out)
            build("bools", out)
            t = self.javap(out, "tuples")
            a = self.javap(out, "arrays")
            b = self.javap(out, "bools")
        self.assertIn("public final class tuples", t)
        self.assertIn("public static int[] divmod(int, int);", t)
        self.assertIn("descriptor: (II)[I", t)
        self.assertIn("public static int[] minmax(ImmutableIntArray);", t)
        self.assertIn("descriptor: (LImmutableIntArray;)LImmutableIntArray;", a)
        self.assertIn("public static boolean xor(boolean, boolean);", b)
        self.assertNotIn("<init>", t)                     # только статические методы функций
        self.assertEqual(len(re.findall(r"public static", t)), 6)

    def test_record_class(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            res = build("records", out, tuple_abi="record")
            self.assertEqual(sorted(res.classes), ["records", "records$split_sumResult", "records$statsResult"])
            r = self.javap(out, "records$split_sumResult")
            m = self.javap(out, "records")
        self.assertIn("public final ImmutableIntArray evens;", r)
        self.assertIn("public final int total;", r)
        self.assertIn("public static records$split_sumResult split_sum(ImmutableIntArray);", m)

    def test_empty_array_init_uses_of(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            build("growarray", out)
            p = subprocess.run(["javap", "-c", "-cp", str(out), "growarray"], capture_output=True, text=True)
        code = clean(p.stdout)
        self.assertIn("newarray       int", code)
        self.assertIn("ImmutableIntArray.of:([I)LImmutableIntArray;", code)
        self.assertEqual(code.count("ImmutableIntArray.with:(II)LImmutableIntArray;"), 2)


class Syntax(unittest.TestCase):
    """ТЕСТ JVM: СИНТАКСИС — новые конструкции (T0): токены, AST, обессахаривание."""

    def test_tokens_of_tuple_assign(self):
        toks = [(t.kind, t.lexeme) for t in Lexer("q, r = f(x);").tokens()]
        self.assertEqual(toks, [("IDENT", "q"), (",", ","), ("IDENT", "r"), ("=", "="), ("IDENT", "f"),
                                ("(", "("), ("IDENT", "x"), (")", ")"), (";", ";"), ("EOF", "")])

    def test_function_keyword_optional(self):
        r = parse((TESTS / "syntax" / "pos_no_function_kw.funny").read_text(encoding="utf-8"))
        self.assertTrue(r.ok, [str(d) for d in r.diagnostics])
        self.assertEqual(r.program.functions[0].name, "growarray")
        self.assertEqual(str(r.program.functions[0].returns_type), "array<int>")

    def test_multiple_returns_ast(self):
        r = parse((TESTS / "syntax" / "pos_multi_returns.funny").read_text(encoding="utf-8"))
        self.assertTrue(r.ok)
        f, use = r.program.functions
        self.assertEqual(f.all_returns, ["q", "r"])
        self.assertIn("(returns q:int r:int)", to_sexp(f))
        self.assertIn("(= (tuple q r) (call divmod n 7))", to_sexp(use))

    def test_desugar_array_update(self):
        r = parse((TESTS / "syntax" / "pos_nested_update.funny").read_text(encoding="utf-8"))
        s = to_sexp(desugar(r.program))
        self.assertIn("(= b (call store b i (+ (index b i) 1)))", s)
        self.assertIn("(= b (call store b (+ i 1) 0))", s)

    def test_lowering_is_functional_update(self):
        res = compile_source((TESTS / "syntax" / "pos_nested_update.funny").read_text(encoding="utf-8"), "M")
        self.assertTrue(res.ok)
        text = res.ir_before.text()
        self.assertIn("call builtin:store", text)
        self.assertNotIn("array_set", text)

    def test_negative_syntax(self):
        for src, msg in [("f(x: int returns r: int { r = x; }", "expected ',' or ')'"),
                         ("g() returns q: int, { q = 1; }", "expected identifier"),
                         ("g() returns q: int { q, = 1; }", "expected identifier"),
                         ("g() returns q: int { q, r == f(); }", "expected '='"),
                         ("function f() returns r: int { } extra", "expected '(' after function name 'extra'")]:
            with self.subTest(src):
                r = parse(src)
                self.assertFalse(r.ok)
                self.assertIn(msg, str(r.diagnostics[0]))


def neg_output(path: Path) -> str:
    """Что печатает funnyc check (ошибки и предупреждения, как в stderr CLI)."""
    res = compile_source(path.read_text(encoding="utf-8"), "M")
    return "\n".join(d.with_code() for d in res.diagnostics) + "\n"


class Negative(unittest.TestCase):
    """ТЕСТ JVM: НЕГАТИВНЫЕ — эталоны jvm/tests/neg/*.err (обновить: python3 jvm/run_tests.py --update)."""

    def test_snapshots(self):
        files = sorted((TESTS / "neg").glob("*.funny"))
        self.assertGreaterEqual(len(files), 9)
        for f in files:
            with self.subTest(f.name):
                res = compile_source(f.read_text(encoding="utf-8"), "M")
                self.assertFalse(res.ok)
                self.assertTrue(res.errors)
                expected = f.with_suffix(".err").read_text(encoding="utf-8")
                self.assertEqual(neg_output(f), expected)
                for d in res.errors:                       # у каждой ошибки есть позиция
                    self.assertGreater(d.line, 0)
                    self.assertGreater(d.col, 0)


try:
    import z3  # noqa: F401
    HAVE_Z3 = True
except ImportError:
    HAVE_Z3 = False


@unittest.skipUnless(HAVE_Z3, "z3-solver is not installed")
class VcSmt(unittest.TestCase):
    """ТЕСТ JVM: VC/SMT (бонус). SMT-LIB пишется в файлы и решается z3."""

    def verdicts(self, path):
        from jvm.verify import verify_file
        with tempfile.TemporaryDirectory() as tmp:
            rows = verify_file(path, Path(tmp))
            files = sorted(p.name for p in Path(tmp).rglob("*.smt2"))
            text = (next(Path(tmp).rglob("*.smt2"))).read_text(encoding="utf-8")
        self.assertTrue(files)
        self.assertIn("(check-sat)", text)
        self.assertIn("(assert", text)
        return {(fn, vc.split()[0]): (verdict, detail) for _, fn, vc, verdict, detail in rows}

    def test_correct_programs_are_unsat(self):
        v = self.verdicts(ROOT / "lab6" / "programs.funny")
        self.assertEqual({x for x, _ in v.values()}, {"доказано"})
        self.assertGreaterEqual(len({fn for fn, _ in v}), 3)

    def test_wrong_annotations_are_sat_with_model(self):
        v = self.verdicts(ROOT / "lab6" / "examples" / "bad.funny")
        bad = {fn for (fn, _), (verdict, _) in v.items() if verdict == "КОНТРПРИМЕР"}
        self.assertGreaterEqual(len(bad), 3)
        self.assertEqual(v[("clamp_bug", "VC1")][0], "КОНТРПРИМЕР")
        self.assertIn("=", v[("clamp_bug", "VC1")][1])          # модель есть

    def test_contracts_example(self):
        v = self.verdicts(EXAMPLES / "contracts.funny")
        self.assertEqual(v[("isqrt", "VC1")][0], "доказано")
        self.assertEqual(v[("isqrt", "VC2")][0], "доказано")
        self.assertEqual(v[("bad_abs", "VC1")], ("КОНТРПРИМЕР", "x=-1"))


if __name__ == "__main__":
    unittest.main()
