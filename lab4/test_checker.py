"""ЭТАП 18.3 [HW3]. Юнит-тесты проверки типов:  python3 -m unittest test_checker -v

Метки над группами (поиск: Ctrl+Shift+F -> «ТЕСТ HW3»):
  ТЕСТ HW3 УНИФИКАЦИИ     — ftypes.Unifier: массивы, func, проверка вхождения, откат
  ТЕСТ HW3 ПОЗИТИВНЫЙ     — корректные программы: 0 ошибок, тип у КАЖДОГО выражения
  ТЕСТ HW3 НЕГАТИВНЫЙ     — конкретные ошибки с точной позицией; много ошибок за раз
  ТЕСТ HW3 УСТОЙЧИВОСТИ   — испорченные программы: проверка не падает и не зависает
"""
import json
import random
import unittest
from pathlib import Path

import ftypes as T
from semantic import analyze
from ftypes import BOOL, INT, STRING, ArrayT, FuncT
from funny_ast import EXPR_NODES, Ident, VarDecl, to_dict
from lexer import Lexer
from semantic import walk as _all_nodes

TESTS = Path(__file__).resolve().parent / "tests"
TYPES = TESTS / "extra"


def errors(src, implicit=False):
    return [(d.code or "syntax", d.line, d.col) for d in analyze(src, implicit).diagnostics if d.severity == "error"]


def wrap(body, header="function f(n: int, s: string, a: int[]) returns r: int"):
    return f"{header} {{\n{body}\n}}"


# ТЕСТ HW3 УНИФИКАЦИИ (ЭТАП 14).
class UnifyTest(unittest.TestCase):
    def setUp(self):
        self.u = T.Unifier()

    def test_prims(self):
        self.assertTrue(self.u.unify(INT, INT))
        self.assertFalse(self.u.unify(INT, BOOL))
        self.assertFalse(self.u.unify(STRING, ArrayT(STRING)))

    def test_type_variable_and_arrays(self):
        v = self.u.fresh()
        self.assertTrue(self.u.unify(ArrayT(v), ArrayT(ArrayT(INT))))
        self.assertEqual(T.show(v), "array<int>")
        self.assertFalse(self.u.unify(v, ArrayT(BOOL)))

    def test_func_types(self):
        r = self.u.fresh()
        self.assertTrue(self.u.unify(FuncT([INT, STRING], BOOL), FuncT([INT, STRING], r)))
        self.assertEqual(T.show(r), "bool")
        self.assertFalse(self.u.unify(FuncT([INT], BOOL), FuncT([INT, INT], BOOL)))   # разная арность
        self.assertEqual(T.show(FuncT([INT, ArrayT(BOOL)], STRING)), "func(int, array<bool>) -> string")

    def test_occurs_check(self):
        v = self.u.fresh()
        self.assertFalse(self.u.unify(v, ArrayT(v)))
        self.assertTrue(self.u.occurs_failure)

    def test_failed_unify_rolls_back(self):
        a, b = self.u.fresh(), self.u.fresh()
        self.assertFalse(self.u.unify(FuncT([a, INT], BOOL), FuncT([STRING, b], STRING)))
        self.assertEqual((T.show(a), T.show(b)), ("?T1", "?T2"))     # привязки откатились

    def test_error_type_is_compatible_with_everything(self):
        self.assertTrue(self.u.unify(T.ERROR, ArrayT(INT)))


# ТЕСТ HW3 ПОЗИТИВНЫЙ.
class PositiveTest(unittest.TestCase):
    def test_positive_files_are_fully_annotated(self):
        for path in sorted(TYPES.glob("pos_*.funny")) + sorted(TESTS.glob("pos_*.funny")):
            with self.subTest(path.name):
                src = path.read_text(encoding="utf-8")
                res = analyze(src, implicit="--implicit" in src.splitlines()[0])
                self.assertEqual(res.errors, [])
                exprs = [n for n in _all_nodes(res.program) if isinstance(n, EXPR_NODES)]
                self.assertTrue(exprs)
                for e in exprs:
                    where = f"{type(e).__name__} at {e.pos[0]}:{e.pos[1]}"
                    self.assertIsNotNone(getattr(e, "ty", None), f"{where}: нет типа")
                    self.assertFalse(T.free_vars(e.ty), f"{where}: тип не выведен")
                    self.assertFalse(T.has_error(e.ty), f"{where}: тип <error>")
                    if isinstance(e, Ident):
                        self.assertIsNotNone(getattr(e, "symbol", None), f"{where}: имя не связано с объявлением")

    def test_annotated_json(self):
        res = analyze("function f(a: array<int>) returns r: int { var i = 0; r = a[i] + 1; }")
        fn = to_dict(res.program, with_types=True)["functions"][0]
        self.assertEqual(fn["type"], "func(array<int>) -> int")
        var, assign = fn["body"]["stmts"]
        self.assertEqual((var["type"], var["inferred"]), ("int", True))
        rhs = assign["value"]
        self.assertEqual(rhs["type"], "int")
        self.assertEqual(rhs["signature"], "func(int, int) -> int")
        self.assertEqual(rhs["left"]["base"]["ref"], "param")
        self.assertEqual(rhs["left"]["base"]["decl"], "1:12")
        json.dumps(fn)

    def test_overload_choice_is_recorded(self):
        res = analyze('function f(s: string, n: int) returns r: bool { r = s + "x" == s and n + 1 > n; }')
        sigs = {T.show(n.signature) for n in _all_nodes(res.program) if getattr(n, "signature", None)}
        self.assertTrue({"func(string, string) -> string", "func(int, int) -> int",
                         "func(int, int) -> bool"} <= sigs)

    def test_inference_bonus(self):
        res = analyze(wrap('var x; x = "a"; var e = []; e = [true]; y = n > 1; var p = []; '
                           'var q = []; var z = p[0] + q[0]; p = ["s"]; q = ["t"]; r = 0;'), implicit=True)
        self.assertEqual(res.errors, [])
        types = {d.name: T.show(d.ty) for d in _all_nodes(res.program) if isinstance(d, VarDecl)}
        self.assertEqual(types, {"x": "string", "e": "array<bool>", "p": "array<string>", "q": "array<string>", "z": "string"})
        y = res.analyzer.globals.children[0].symbols["y"]
        self.assertTrue(y.implicit)
        self.assertEqual(T.show(y.type), "bool")

    def test_functions_visible_before_definition(self):
        self.assertEqual(errors("function a() returns r: int { r = b(); }\n"
                                "function b() returns r: int { r = 1; }"), [])

    def test_hw2_programs_still_parse(self):
        # программы HW2 без типов разбираются; ругается только семантика (E109)
        got = {c for c, _, _ in errors("function f(x) returns r { r = x; }")}
        self.assertEqual(got, {"E109"})


# ТЕСТ HW3 НЕГАТИВНЫЙ: код ошибки + точная позиция.
class NegativeTest(unittest.TestCase):
    CASES = {
        "unknown name": (wrap("r = nn + 1;"), ("E101", 2, 5)),
        "unknown function": (wrap("r = foo(1);"), ("E104", 2, 5)),
        "use before declaration": (wrap("r = x; var x = 1;"), ("E103", 2, 5)),
        "redeclaration": (wrap("var x = 1;\nvar x = 2;"), ("E102", 3, 5)),
        "param redeclared in body": (wrap("var n = 1;"), ("E102", 2, 5)),
        "duplicate parameter": ("function f(a: int, a: int) returns r: int { r = a; }", ("E107", 1, 20)),
        "function redefinition": ("function f() returns r: int { r = 1; }\nfunction f() returns r: int { r = 2; }",
                                  ("E108", 2, 10)),
        "missing annotation": ("function f(x) returns r: int { r = 1; }", ("E109", 1, 12)),
        "incompatible assignment": (wrap("r = true;"), ("E201", 2, 1)),
        "incompatible initializer": (wrap("var b: bool = 1;"), ("E201", 2, 15)),
        "condition not bool": (wrap("if (n) { r = 1; }"), ("E202", 2, 5)),
        "bad operand types": (wrap('r = n + "x";'), ("E203", 2, 5)),
        "wrong argument count": ("function g(x: int) returns r: int { r = g(1, 2); }", ("E204", 1, 41)),
        "wrong argument type": ('function g(x: int) returns r: int { r = g("1"); }', ("E205", 1, 43)),
        "variable called": (wrap("r = n(1);"), ("E105", 2, 5)),
        "function as value": ("function g() returns r: int { r = g; }", ("E106", 1, 35)),
        "index not int": (wrap("r = a[true];"), ("E206", 2, 7)),
        "not an array": (wrap("r = n[0];"), ("E207", 2, 5)),
        "mixed array literal": (wrap("var m = [1, true];"), ("E210", 2, 13)),
        "cannot infer": (wrap("var x; r = 1;"), ("E208", 2, 5)),
        "infinite type": (wrap("var x; x = [x]; r = 1;"), ("E209", 2, 8)),
        "out of scope": (wrap("{ var t = 1; } r = t;"), ("E101", 2, 20)),
    }

    def test_specific_errors_with_positions(self):
        for name, (src, expected) in self.CASES.items():
            with self.subTest(name):
                self.assertIn(expected, errors(src))

    def test_every_message_has_position_and_text(self):
        for path in sorted(TYPES.glob("neg_*.funny")) + sorted(TESTS.glob("neg_*.funny")):
            src = path.read_text(encoding="utf-8")
            res = analyze(src, implicit="--implicit" in src.splitlines()[0])
            with self.subTest(path.name):
                self.assertTrue(res.errors)
                n_lines = len(src.splitlines())
                for d in res.diagnostics:
                    text = str(d)
                    self.assertTrue(1 <= d.line <= n_lines and d.col >= 1, text)
                    self.assertGreater(len(d.message), 15, text)
                    self.assertIn(f" at {d.line}:{d.col}", text)
                    if d.code:
                        self.assertRegex(d.code, r"^[EW]\d{3}$")

    def test_does_not_stop_after_first_error(self):
        res = analyze((TYPES / "neg_13_many_errors.funny").read_text(encoding="utf-8"))
        codes = {d.code for d in res.errors}
        self.assertGreaterEqual(len(res.errors), 10)
        self.assertTrue({"E101", "E104", "E107", "E108", "E201", "E202", "E203", "E204", "E205", "E206"} <= codes)

    def test_syntax_errors_do_not_hide_type_errors(self):
        got = {c for c, _, _ in errors("function f(x: int) returns r: int { r = ; r = true; }")}
        self.assertEqual(got, {"syntax", "E201"})

    def test_broken_header_does_not_cause_unknown_function(self):
        src = "function g(x: int returns r: int { r = x; }\nfunction f() returns r: int { r = g(1); }"
        self.assertNotIn("E104", {c for c, _, _ in errors(src)})

    def test_var_required_by_default(self):
        src = wrap("x = 1; r = x;")
        self.assertEqual(errors(src, implicit=True), [])             # флаг --implicit (как в HW2)
        self.assertEqual([c for c, _, _ in errors(src)], ["E101"])   # по умолчанию: одна ошибка, без каскада

    def test_error_type_does_not_cascade(self):
        src = wrap("var x = unknown; var y = x + 1; if (x) { r = x[0]; } r = y * 2;")
        self.assertEqual(errors(src), [("E101", 2, 9)])


# ТЕСТ HW3 СЛАЙДОВ: примеры и формулировки из презентации — дословно.
class SlideExamplesTest(unittest.TestCase):
    def messages(self, src):
        return [str(d) for d in analyze(src).errors]

    def test_slide_19_multiple_errors(self):
        src = (TESTS / "neg_multiple_errors.funny").read_text(encoding="utf-8")
        self.assertEqual(self.messages(src), ["error: use of undeclared 'y' at 2:7",
                                              "error: cannot assign int to bool at 3:17",
                                              "error: cannot assign bool to int at 4:12"])

    def test_slide_23_no_cascade_two_errors_not_five(self):
        self.assertEqual(self.messages("function f() returns r: int {\n  r = y + 1 + z;\n}"),
                         ["error: use of undeclared 'y' at 2:7", "error: use of undeclared 'z' at 2:15"])

    def test_slide_21_one_error_not_three(self):
        self.assertEqual(self.messages("function f() returns r: int {\n  r = y + 1;\n}"),
                         ["error: use of undeclared 'y' at 2:7"])

    def test_slide_wording(self):
        cases = {
            "function f() returns r: int { var x: int = 1; var x: int = 2; }": "redeclaration of 'x'",
            "function f() returns r: int { r = foo(1); }": "unknown function 'foo'",
            "function f() returns r: int { r = true; }": "cannot assign bool to int",
            "function f(x: int) returns r: int { if (x) { } }": "if condition must be bool, got int",
            "function f(x: int) returns r: int { while (x) { } }": "while condition must be bool, got int",
            "function add(a: int, b: int) returns r: int { r = add(1); }": "function 'add' expects 2 args, got 1",
            "function add(a: int, b: int) returns r: int { r = add(true, 1); }":
                "argument 1 of 'add': expected int, got bool",
            "function f(a: array<int>) returns r: int { r = a[true]; }": "array index must be int, got bool",
            "function f(x: int) returns r: int { r = x[0]; }": "cannot index int",
        }
        for src, msg in cases.items():
            with self.subTest(msg):
                got = [d.message for d in analyze(src).errors]
                self.assertIn(msg, got)

    def test_array_types_do_not_unify(self):
        from errors import SemanticError
        self.assertEqual(T.show(T.unify(ArrayT(INT), ArrayT(INT))), "array<int>")
        with self.assertRaises(SemanticError):
            T.unify(ArrayT(INT), ArrayT(BOOL))

    def test_two_passes_mutual_recursion(self):
        self.assertEqual(errors("function a() returns r: int { r = b(); }\n"
                                "function b() returns r: int { r = a(); }"), [])

    def test_scope_stack(self):
        from symbols import Symbol, SymbolTable
        t = SymbolTable()
        t.enter_scope("function")
        t.declare(Symbol("x", "param", INT, 1, 1))
        t.enter_scope("block")
        t.declare(Symbol("x", "local", BOOL, 2, 1))           # скрывает внешнюю x
        self.assertEqual(T.show(t.lookup("x").type), "bool")  # lookup снизу вверх
        t.exit_scope()
        self.assertEqual(T.show(t.lookup("x").type), "int")   # после pop снова видна внешняя
        self.assertIsNotNone(t.declare(Symbol("x", "local", INT, 3, 1)))   # redeclaration в той же области


# ТЕСТ HW3 УСТОЙЧИВОСТИ: 600 испорченных программ — анализ не падает, у ошибок есть позиция.
class FuzzTest(unittest.TestCase):
    def test_mutants(self):
        rnd = random.Random(2026)
        sources = [p.read_text(encoding="utf-8") for p in sorted(TYPES.glob("*.funny")) + sorted(TESTS.glob("*.funny"))]
        vocab = ["(", ")", "{", "}", "[", "]", ";", ",", ":", "=", "+", "==", "<", "var", "if", "x", "1",
                 '"s"', "int", "bool", "string", "true", "not", "function", "returns", "length", "str"]
        for _ in range(600):
            toks = [t.lexeme for t in Lexer(rnd.choice(sources)).tokens() if t.kind != "EOF"]
            for _ in range(rnd.randint(1, 3)):
                i = rnd.randrange(len(toks))
                op = rnd.random()
                if op < 0.4:
                    del toks[i]
                elif op < 0.7:
                    toks.insert(i, rnd.choice(vocab))
                else:
                    toks[i] = rnd.choice(vocab)
            res = analyze(" ".join(toks))
            for d in res.diagnostics:
                self.assertTrue(d.line >= 1 and d.col >= 1, str(d))


if __name__ == "__main__":
    unittest.main()
