"""Integration/regression tests for semantic HW3 -> HW4 -> interpreter."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from semantic import analyze
from hw4.cfg import build_cfg, reachable_blocks
from hw4.interpreter import Interpreter
from hw4.ir import ModuleIR
from hw4.liveness import analyze_liveness, interference_graph
from hw4.lowering import lower_program
from hw4.optimize import OptimizationOptions, optimize_program

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "hw4" / "examples"


def compile_source(source, **opts):
    sem = analyze(source)
    if not sem.ok:
        raise AssertionError("HW3 semantic error: " + "; ".join(map(str, sem.errors)))
    before = lower_program(sem.program)
    # Test helper explicitly requests the standard optimized configuration;
    # public API and CLI both default to all optimizations disabled.
    if not opts:
        opts = {"const_prop": True, "algebra": True, "dce": True}
    return before, optimize_program(before, OptimizationOptions(**opts))


def compile_file(path, **opts):
    return compile_source(path.read_text(encoding="utf-8"), **opts)


# ЗАЩИТА_HW4_В30_TESTS: Сравниваем до/после результат И изменения входных массивов.
def run_pair(before, after, name, args):
    inputs1, inputs2 = copy.deepcopy(args), copy.deepcopy(args)
    result1 = Interpreter(before).run(name, inputs1)
    result2 = Interpreter(after).run(name, inputs2)
    assert (result1, inputs1) == (result2, inputs2), (name, args, result1, result2)
    return result1


class IRGenerationTests(unittest.TestCase):
    def test_uses_annotated_hw3(self):
        result = analyze("function f(x: int) returns r: int { r = x + 1; }")
        self.assertTrue(result.ok)
        code = lower_program(result.program)
        self.assertEqual(code.functions[0].return_type, "int")
        self.assertEqual(code.functions[0].params[0].type, "int")
        self.assertEqual(code.functions[0].instructions[-1].op, "return")
        self.assertTrue(any(i.op == "binop" for i in code.functions[0].instructions))

    def test_requires_semantic_annotations(self):
        from funny_ast import Program, Function, Block
        with self.assertRaisesRegex(ValueError, "annotations"):
            lower_program(Program([Function("f", [], "r", None, None, Block([]))]))

    def test_cfg_edges_are_consistent(self):
        before, _ = compile_file(EXAMPLES / "branch.funny")
        for fun in before.functions:
            cfg = build_cfg(fun)
            self.assertTrue(len(cfg.blocks) >= 4)
            self.assertEqual(set(cfg.by_label), reachable_blocks(cfg))
            for b in cfg.blocks:
                for succ in b.successors:
                    self.assertIn(b.label, cfg.by_label[succ].predecessors)
            self.assertIn("digraph", cfg.to_dot())

    def test_shadowing_separate_slots(self):
        before, after = compile_file(ROOT / "tests" / "pos_shadowing.funny")
        slots = [v.value for v in before.functions[0].locals if v.value.startswith("x@")]
        self.assertEqual(len(slots), 2)
        for x in (-4, 0, 5):
            self.assertEqual(run_pair(before, after, "shadow", [x]), 2*x + (1 if x > 0 else 0))

    def test_json_roundtrip(self):
        before, after = compile_file(EXAMPLES / "calls_arrays.funny")
        for module in (before, after):
            restored = ModuleIR.from_dict(json.loads(json.dumps(module.to_dict())))
            self.assertEqual(module.to_dict(), restored.to_dict())
            self.assertEqual(Interpreter(restored).run("use", []), 8)

    def test_cfg_liveness_through_loop(self):
        before, _ = compile_file(EXAMPLES / "loop.funny")
        cfg = build_cfg(before.functions[0])
        live = analyze_liveness(cfg)
        header = next(b for b in cfg.blocks if "while_cond" in b.label)
        self.assertIn("i@", " ".join(live.live_in[header.label]))
        self.assertIn("s@", " ".join(live.live_in[header.label]))


class OptimizationTests(unittest.TestCase):
    def test_instruction_reduction(self):
        before, after = compile_file(EXAMPLES / "arithmetic.funny")
        count = lambda module: len([i for i in module.functions[0].instructions if i.op != "label"])
        self.assertLess(count(after), count(before))
        for x in (-100, 0, 1, 100):
            self.assertEqual(run_pair(before, after, "arithmetic", [x]), x + 15)

    def test_flags_independent(self):
        source = (EXAMPLES / "arithmetic.funny").read_text(encoding="utf-8")
        before, none = compile_source(source, const_prop=False, algebra=False, dce=False, cse=False)
        self.assertEqual(before.to_dict(), none.to_dict())
        for options in (
            dict(const_prop=True, algebra=False, dce=False),
            dict(const_prop=False, algebra=True, dce=False),
            dict(const_prop=False, algebra=False, dce=True),
            dict(const_prop=False, algebra=False, dce=False, cse=True),
        ):
            old, new = compile_source(source, **options)
            self.assertEqual(run_pair(old, new, "arithmetic", [23]), 38)

    def test_presentation_demo_behavior(self):
        before, after = compile_file(EXAMPLES / "presentation_demo.funny")
        for x in (-5, 0, 1, 4):
            self.assertEqual(run_pair(before, after, "f", [x]), x + 12 if x > 0 else 0)

    def test_branch_and_short_circuit(self):
        before, after = compile_file(EXAMPLES / "branch.funny")
        for x in (-9, -1, 0, 1, 2, 9):
            self.assertEqual(run_pair(before, after, "branch", [x]), abs(x))
            expected = (x == 0 or 10 // x > 1)
            self.assertEqual(run_pair(before, after, "short_circuit", [x]), expected)

    def test_loop_inputs(self):
        before, after = compile_file(EXAMPLES / "loop.funny")
        for n in range(25):
            self.assertEqual(run_pair(before, after, "sum_to", [n]), n*(n+1)//2)

    def test_arrays_calls_and_alias(self):
        before, after = compile_file(EXAMPLES / "calls_arrays.funny")
        self.assertEqual(run_pair(before, after, "use", []), 8)
        self.assertEqual(run_pair(before, after, "increment", [[4, 5]]), 5)

    def test_nested_array_assignment(self):
        source = """function f(a: int[][]) returns r: int {
          a[0][1] = 5;
          r = a[0][1];
        }"""
        before, after = compile_source(source)
        self.assertEqual(run_pair(before, after, "f", [[[1, 2], [3, 4]]]), 5)

    def test_string_concat_and_builtins(self):
        before, after = compile_file(ROOT / "tests" / "extra" / "pos_02_strings.funny")
        self.assertEqual(run_pair(before, after, "describe", [3, True]), "n=3, ok=true")
        self.assertEqual(run_pair(before, after, "greet", ["A", 2]), "Hello, A! Hello, A! ")

    def test_recursion_and_mutual_recursion(self):
        before, after = compile_file(ROOT / "tests" / "extra" / "pos_04_calls_recursion.funny")
        for n in (0, 1, 2, 5, 7):
            self.assertEqual(run_pair(before, after, "fact", [n]), __import__('math').factorial(n))
        self.assertEqual(run_pair(before, after, "is_even", [10]), True)
        self.assertEqual(run_pair(before, after, "gcd", [12, 18]), 6)
        self.assertEqual(run_pair(before, after, "main", []), "120 true 6")

    def test_int32_and_truncation(self):
        source = """function f(x: int) returns r: int {
          r = (2147483647 + 1) + x;
        }
        function div(x: int) returns r: int { r = x / 2; }"""
        before, after = compile_source(source)
        self.assertEqual(run_pair(before, after, "f", [0]), -2147483648)
        self.assertEqual(run_pair(before, after, "div", [-3]), -1)

    def test_jvm_min_int_and_out_of_range_literal(self):
        before, after = compile_source(
            "function f() returns r: int { r = -2147483648; }")
        self.assertEqual(run_pair(before, after, "f", []), -2147483648)
        with self.assertRaisesRegex(ValueError, "outside JVM int32"):
            compile_source("function f() returns r: int { r = 2147483648; }")

    def test_java_utf16_string_semantics(self):
        before, after = compile_source(
            'function length_test() returns r: int { r = length("😀"); }\n'
            'function order_test() returns r: bool { r = "\ue000" < "😀"; }')
        self.assertEqual(run_pair(before, after, "length_test", []), 2)
        self.assertEqual(run_pair(before, after, "order_test", []), False)

    def test_cse_with_kills(self):
        source = """function f(x: int) returns r: int {
          var y: int = x + 1;
          var a: int = x * 2;
          var b: int = x * 2;
          x = x + 1;
          var c: int = x * 2;
          r = a + b + c + y;
        }"""
        before, after = compile_source(source, const_prop=False, algebra=False, dce=True, cse=True)
        self.assertEqual(run_pair(before, after, "f", [10]), 73)
        self.assertLess(len(after.functions[0].instructions), len(before.functions[0].instructions))

    # ЗАЩИТА_HW4_В19_TEST: Исключение /0 обязано сохраниться после оптимизаций.
    def test_preserve_may_throw(self):
        source = """function f(x: int) returns r: int {
            var discarded = 3 / x;
            r = 4;
        }"""
        before, after = compile_source(source)
        for module in (before, after):
            with self.assertRaises(ZeroDivisionError):
                Interpreter(module).run("f", [0])

    def test_coloring_is_proper(self):
        for path in EXAMPLES.glob("*.funny"):
            before, after = compile_file(path)
            for module in (before, after):
                for fun in module.functions:
                    graph = interference_graph(fun)
                    for a, b in graph.edges:
                        self.assertNotEqual(graph.colors[a], graph.colors[b])
                    self.assertLessEqual(graph.color_count, len(graph.types))
                    self.assertIn("graph interference", graph.to_dot())

    def test_every_original_hw3_positive_compiles(self):
        positive = sorted((ROOT / "tests").glob("pos_*.funny"))
        self.assertGreaterEqual(len(positive), 10)
        for source in positive:
            with self.subTest(source=source.name):
                compile_file(source)


class CLITests(unittest.TestCase):
    def test_cli_outputs_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, "-m", "hw4", str(EXAMPLES / "loop.funny"),
                 "--out", tmp, "--run", "sum_to", "--args", "[10]", "--verify"],
                cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("verification: PASS", result.stdout)
            files = ("ir.before.json", "ir.after.json", "ir.before.txt", "ir.after.txt",
                     "cfg.before.sum_to.dot", "cfg.after.sum_to.dot",
                     "interference.after.sum_to.dot", "interference.after.sum_to.txt",
                     "metrics.json", "execution.json", "liveness.after.sum_to.json")
            for filename in files:
                self.assertTrue((Path(tmp) / filename).is_file(), filename)
            self.assertEqual(json.loads((Path(tmp) / "execution.json").read_text())["after"], 55)

    # ЗАЩИТА_HW4_В24_TEST: Без --opt IR совпадает, с флагами оптимизируется.
    def test_cli_default_off_and_presentation_opt_syntax(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = str(EXAMPLES / "arithmetic.funny")
            def cli(*extra):
                run = subprocess.run(
                    [sys.executable, "-m", "hw4", source, "--out", str(tmp_path), *extra],
                    cwd=ROOT, text=True, capture_output=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                return (json.loads((tmp_path / "ir.before.json").read_text()),
                        json.loads((tmp_path / "ir.after.json").read_text()),
                        json.loads((tmp_path / "metrics.json").read_text()))

            before, after, stats = cli()
            self.assertEqual(before, after)
            self.assertEqual(stats["options"], dict(const_prop=False, algebra=False,
                                                     dce=False, cse=False))
            before, after, stats = cli("--opt=const,algebraic,dce")
            self.assertNotEqual(before, after)
            self.assertLess(stats["functions"]["after"]["arithmetic"]["instructions"],
                            stats["functions"]["before"]["arithmetic"]["instructions"])
            self.assertEqual(stats["options"], dict(const_prop=True, algebra=True,
                                                     dce=True, cse=False))
            before, after, stats = cli("--opt=const,algebraic,dce", "--no-algebra")
            self.assertEqual(stats["options"]["algebra"], False)
            before, after, stats = cli("--opt=const,algebraic,dce", "--no-opt")
            self.assertEqual(before, after)

    def test_cli_semantic_errors_do_not_generate(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, "-m", "hw4", str(ROOT / "tests" / "neg_undeclared.funny"),
                 "--out", tmp], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertFalse((Path(tmp) / "ir.before.json").exists())


if __name__ == "__main__":
    unittest.main()
