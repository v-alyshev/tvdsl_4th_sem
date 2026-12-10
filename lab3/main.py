"""CLI Funny: парсер (HW2) + проверка имён и типов (HW3) — точка входа.

ОБЩАЯ СХЕМА: что происходит от текста программы до AST
(поиск по этапам в PyCharm: Ctrl+Shift+F -> «ЭТАП»)

  funny.lex ─[ЭТАП 1: dfa_build.py]─> dfa.json          (один раз, при изменении токенов)
                                         │
  текст ─────[ЭТАП 2: lexer.py]──────> токены {kind, lexeme, line, col}
                                         │
  grammar.txt ─[ЭТАП 3]─ LL(1)-форма ─[ЭТАП 4: ll1.py]─> FIRST, FOLLOW, M, 0 конфликтов
                                         │                 (по ним выбраны ветки и якоря)
             [ЭТАПЫ 5–8: parser.py] рекурсивный спуск, один токен вперёд
                                         │ ── ошибка? ─> [ЭТАП 9: паника] пропуск до якоря,
                                         │               сообщение «... at строка:столбец»,
                                         │               разбор продолжается
             [ЭТАП 10: funny_ast.py] AST ─> JSON / S-выражение / desugar
                                         │
  ───────────────────────────────────── HW3 ─────────────────────────────────────
                                         │
             [ЭТАП 15: symbols.py] таблица символов: области builtins > global > function > block
             [ЭТАП 16: semantic.py] имена и типы; [ЭТАП 14: ftypes.py] унификация типов
                                         │ ── ошибка? ─> [ЭТАП 17: errors.py] error: use of undeclared 'y' at 2:7,
                                         │               «фиктивный» тип <error>, анализ идёт дальше
             [ЭТАП 18: funny_ast.py] аннотированный AST: тип у каждого выражения
                                         │
             [ЭТАП 11: main.py] печать: AST в stdout, ошибки в stderr
             [ЭТАП 12, 18: run_tests.py, main.py --test, test_parser.py, test_checker.py] проверки

  ЭТАП 1.  Таблица лексера: funny.lex -> НКА -> ДКА -> min ДКА -> dfa.json (конвейер HW1)
  ЭТАП 2.  Лексер: текст -> токены с позициями, next_token() / peek()
  ЭТАП 3.  Грамматика: убрать левую рекурсию, факторизовать -> LL(1)-форма
  ЭТАП 4.  FIRST / FOLLOW / таблица M[A, a], проверка, что конфликтов нет
  ЭТАП 5.  Каркас парсера: текущий токен, advance / expect
  ЭТАП 6.  Программа, функция, параметры
  ЭТАП 7.  Операторы: block, присваивание, if, while, assert, assume
  ЭТАП 8.  Выражения: лесенка приоритетов (ПРИОРИТЕТ 1–7)
  ЭТАП 9.  Ошибки: режим паники, якоря, защита от зацикливания
  ЭТАП 10. AST: узлы, JSON, S-выражения, сахар массивов
  ЭТАП 11. CLI: разбор аргументов, вывод результата
  ЭТАП 12. Тесты: snapshot (tests/) и юнит-тесты (test_parser.py)
  --- HW3 ---
  ЭТАП 13. Расширение языка: аннотации x: int, var, строки, литералы массивов, a[i][j]
  ЭТАП 14. Типы и унификация (ftypes.py)
  ЭТАП 15. Таблица символов, области видимости (symbols.py)
  ЭТАП 16. Проверка имён и типов, перегрузки, вывод типов локальных (semantic.py)
  ЭТАП 17. Диагностика: код, позиция, пояснение; не останавливаемся на первой ошибке
  ЭТАП 18. Аннотированный AST (JSON с "type", S-выражение x:int) и тесты HW3

Команды:

  python3 main.py prog.funny --semantic             [HW3] аннотированный AST (JSON) + ошибки
  python3 main.py prog.funny --semantic --sexp      [HW3] то же S-выражением: (+ x:int 1:int):int
  python3 main.py prog.funny --semantic --symbols   [HW3] таблица символов (области видимости)
  python3 main.py prog.funny --semantic --warnings  [HW3] + предупреждения (сокрытие имени, ...)
  python3 main.py prog.funny --semantic --codes     [HW3] + коды ошибок: error[E201]: ...
  python3 main.py prog.funny --semantic --report    [HW3] один JSON: {"ast", "diagnostics"}
  python3 main.py prog.funny --semantic --implicit  [HW3] x = e; без var объявляет x (как в HW2)
  python3 main.py prog.funny              AST в JSON (только парсер, как в HW2)
  python3 main.py prog.funny --desugar    a[i] = v  ->  a = store(a, i, v)
  python3 main.py prog.funny --no-pos     JSON без позиций
  python3 main.py prog.funny --tokens     поток токенов от лексера
  python3 main.py -e 'function f() returns r { }'
  python3 main.py --test                  все snapshot-тесты: HW3 tests/, tests/extra/, парсер tests/parser/
  python3 main.py --test -v               то же + ошибки и позиции под каждым тестом
  python3 main.py --test --update         перезаписать эталоны tests/expected/
  python3 main.py --grammar               FIRST/FOLLOW и проверка LL(1)
  python3 main.py --table                 таблица предсказаний M[A, a] целиком
  python3 main.py --table stmt            строки таблицы только для одного нетерминала

AST печатается в stdout, ошибки — в stderr в формате
  error: expected ')' but got ';' at 3:15                                   (синтаксис, HW2)
  error: use of undeclared 'y' at 2:7                                       (семантика, HW3)
Код выхода: 0 — ошибок нет, 1 — были ошибки, 2 — неверные аргументы/файл.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from pathlib import Path

from semantic import analyze
from funny_ast import desugar, to_dict, to_json, to_sexp
from lexer import Lexer

HERE = Path(__file__).resolve().parent

try:
    from parser import parse
except ImportError:
    # Python 3.8–3.9: встроенный C-модуль `parser` (удалён в 3.10) перекрывает
    # мой parser.py. Загружаем файл явно по пути под другим именем.
    import importlib.util
    _spec = importlib.util.spec_from_file_location("funny_parser", HERE / "parser.py")
    _mod = importlib.util.module_from_spec(_spec)
    sys.modules["funny_parser"] = _mod
    _spec.loader.exec_module(_mod)
    parse = _mod.parse
TESTS = HERE / "tests"
EXPECTED = TESTS / "parser" / "expected"      # тесты парсера HW2 — в tests/parser/
SEM_TESTS = TESTS                             # [HW3] тесты со слайдов: tests/pos_*.funny, neg_*.funny
SEM_EXPECTED = TESTS / "expected"             #   эталоны pos_*.json (AST с типами), neg_*.err (ошибки)
EXTRA_TESTS = TESTS / "extra"                 # [HW3] дополнительные: строки, перегрузки, вывод типов ...
TIMEOUT = 5.0          # секунд на один тест: дольше — считаем, что парсер завис


# ЭТАП 11.1. Один прогон программы: текст -> (stdout, stderr, ok).
#   1) parse(text) — лексер + парсер (ЭТАПЫ 2, 5–9);
#   2) ошибки есть -> все сообщения в stderr, AST не печатается;
#   3) ошибок нет -> при --desugar переписываем a[i] = v (ЭТАП 10.5),
#      затем выводим JSON (ЭТАП 10.3) или S-выражение (ЭТАП 10.4).
def render(text: str, sexp=False, with_pos=True, sugar_free=False):
    """(stdout, stderr, ok) для программы text."""
    result = parse(text)
    if not result.ok:
        return "", "\n".join(map(str, result.diagnostics)) + "\n", False
    program = desugar(result.program) if sugar_free else result.program
    out = to_sexp(program) if sexp else to_json(program, with_pos)
    return out + "\n", "", True


# ЭТАП 18.1 [HW3]. Прогон с проверкой типов (--semantic): текст -> (stdout, stderr, ok).
#   1) analyze(text) — разбор (даже с синтаксическими ошибками) + семантический анализ;
#   2) stdout — аннотированный AST: JSON с "type" у каждого выражения (слайд «Аннотированный
#      AST») или S-выражение с типами; печатается ВСЕГДА, даже при ошибках (у ошибочных
#      выражений тип <error>);
#   3) stderr — ошибки по порядку позиций, формат слайда:  error: <что> at <line>:<col>
#      Предупреждения — только с --warnings, коды E101... — только с --codes.
def render_semantic(text: str, sexp=False, with_pos=True, implicit=False, warnings=False, codes=False):
    res = analyze(text, implicit)
    out = to_sexp(res.program, types=True) if sexp else to_json(res.program, with_pos, with_types=True)
    shown = [d for d in res.diagnostics if warnings or d.severity == "error"]
    err = "".join((d.with_code() if codes else str(d)) + "\n" for d in shown)
    return out + "\n", err, res.ok


def options_of(text: str) -> dict:
    """[HW3] Первая строка теста может задать режим:  // options: --implicit"""
    first = text.splitlines()[0] if text else ""
    return {"implicit": first.startswith("// options:") and "--implicit" in first}


# ЭТАП 12.1. Snapshot-тесты (слайд «Сравнение AST с эталонным»).
# Для каждой программы tests/*.funny берётся вывод парсера и сравнивается с файлом
# в tests/expected/:
#   pos_*.funny -> должен разобраться без ошибок, вывод = JSON AST, эталон pos_*.json;
#   neg_*.funny -> должны быть ошибки, вывод = текст ошибок, эталон neg_*.err.
# Совпало посимвольно — PASS. Любое изменение AST или сообщений сразу видно.
# --update перезаписывает эталоны (после этого их надо проверить глазами!).
# Каждый тест запускается в отдельном потоке с лимитом TIMEOUT: если парсер
# зациклился на ошибке (штраф −2 на слайде), тест упадёт с «завис», а не повиснет.
def snapshot(path: Path) -> str:
    """Что сравнивается с эталоном: JSON AST или текст ошибок."""
    out, err, _ = render(path.read_text(encoding="utf-8"))
    return out or err


def run_with_timeout(fn, *args):
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("v", fn(*args)), daemon=True)
    t.start()
    t.join(TIMEOUT)
    return box.get("v"), t.is_alive()


STMT_NODES = {"Assign", "If", "While", "Assert", "Assume", "Block"}


def outline(node: dict, depth: int = 0) -> list:
    """Краткая схема AST для --test -v: функции и операторы с позициями.
    pos_06:  function f @1:1 / Assign r @1:27 / Assign a[...] @1:37"""
    kind = node["node"]
    pad = "  " * depth
    if kind == "Program":
        return [line for fn in node["functions"] for line in outline(fn, depth)]
    if kind == "Function":
        return [f"{pad}function {node['name']} @{node['pos']}"] + outline(node["body"], depth + 1)
    if kind == "Block":
        return [line for st in node["stmts"] for line in outline(st, depth)]
    if kind == "Assign":
        t = node["target"]
        name = t["name"] if t["node"] == "Ident" else t["base"]["name"] + "[...]"
        return [f"{pad}Assign {name} @{node['pos']}"]
    lines = [f"{pad}{kind} @{node['pos']}"]
    for key in ("then", "else", "body"):
        if isinstance(node.get(key), dict):
            lines += outline(node[key], depth + 1)
    return lines


def cmd_test(update: bool, verbose: bool = False) -> int:
    files = sorted((TESTS / "parser").glob("*.funny"))
    EXPECTED.mkdir(exist_ok=True)
    passed = 0
    for f in files:
        positive = f.name.startswith("pos_")
        exp_file = EXPECTED / (f.stem + (".json" if positive else ".err"))
        got, hung = run_with_timeout(snapshot, f)
        if hung:
            status, note = "FAIL", f"завис дольше {TIMEOUT} с"
        else:
            is_error = not got.lstrip().startswith("{")
            if positive == is_error:
                status = "FAIL"
                note = "ожидался успешный разбор" if positive else "ожидалась ошибка"
            elif update:
                exp_file.write_text(got, encoding="utf-8")
                status, note = "PASS", "эталон обновлён"
            elif not exp_file.exists():
                status, note = "FAIL", f"нет эталона {exp_file.name} (запусти --test --update)"
            elif exp_file.read_text(encoding="utf-8") != got:
                status, note = "FAIL", f"вывод отличается от {exp_file.name}"
            else:
                status = "PASS"
                n_err = got.count("error:")
                word = ("ошибка" if n_err % 10 == 1 and n_err % 100 != 11 else
                        "ошибки" if 2 <= n_err % 10 <= 4 and not 12 <= n_err % 100 <= 14 else "ошибок")
                note = "AST совпал" if positive else f"{n_err} {word}"
        passed += status == "PASS"
        print(f"{status}  {'parser/' + f.name:<45} {note}")
        if status == "FAIL" and not hung:
            print("      " + got.strip().replace("\n", "\n      ")[:600])
        elif verbose and not hung:
            # -v: показать позиции. Негативные — сами ошибки «... at строка:столбец»,
            # позитивные — функции и операторы из AST с их позициями.
            if positive:
                lines = outline(json.loads(got))
            else:
                lines = got.strip().splitlines()
            for line in lines:
                print("        " + line)
    pos = sum(f.name.startswith("pos_") for f in files)
    print(f"\nИТОГО: {passed}/{len(files)} PASS  (позитивных {pos}, негативных {len(files) - pos})")
    return 0 if passed == len(files) else 1


# ЭТАП 18.2 [HW3]. Snapshot-тесты семантики.
#   tests/pos_*.funny, neg_*.funny — 10 + 12 тестов со слайдов «Позитивные / Негативные тесты»;
#     эталон pos_*.json — аннотированный AST (stdout --semantic), neg_*.err — ошибки (stderr);
#   tests/extra/*.funny — дополнительные (строки, перегрузки, вывод типов, ...); эталон *.out —
#     все сообщения (и предупреждения) + у позитивных AST S-выражением с типами.
# Кроме совпадения с эталоном проверяется: pos — ни одной ошибки, neg — хотя бы одна,
# у каждого сообщения есть позиция line:col и текст.
def semantic_snapshot(path: Path, extra: bool) -> str:
    text = path.read_text(encoding="utf-8")
    opts = options_of(text)
    positive = path.name.startswith("pos_")
    if not extra:
        out, err, _ = render_semantic(text, **opts)
        return out if positive else err
    res = analyze(text, **opts)
    lines = [d.with_code() for d in res.diagnostics] or ["(no diagnostics)"]
    lines.append(res.summary())
    if positive:
        lines += ["", "=== annotated AST ===", to_sexp(res.program, types=True)]
    return "\n".join(lines) + "\n"


def cmd_test_semantic(update: bool, verbose: bool = False, extra: bool = False) -> int:
    folder = EXTRA_TESTS if extra else SEM_TESTS
    exp_dir = folder / "expected"
    exp_dir.mkdir(exist_ok=True)
    files = sorted(folder.glob("*.funny"))
    passed = 0
    for f in files:
        text = f.read_text(encoding="utf-8")
        res = analyze(text, **options_of(text))
        got = semantic_snapshot(f, extra)
        positive = f.name.startswith("pos_")
        exp_file = exp_dir / (f.stem + (".out" if extra else ".json" if positive else ".err"))
        problems = []
        if positive and res.errors:
            problems.append(f"ожидалось без ошибок, есть {len(res.errors)}")
        if not positive and not res.errors:
            problems.append("ожидалась хотя бы одна ошибка")
        if any(d.line < 1 or d.col < 1 or not d.message for d in res.diagnostics):
            problems.append("сообщение без позиции")
        if update:
            exp_file.write_text(got, encoding="utf-8")
        elif not exp_file.exists():
            problems.append(f"нет эталона {exp_file.name} (запусти --test --update)")
        elif exp_file.read_text(encoding="utf-8") != got:
            problems.append(f"вывод отличается от {exp_file.name}")
        status = "FAIL" if problems else "PASS"
        passed += not problems
        name = ("extra/" if extra else "") + f.name
        n = len(res.errors)
        word = ("ошибка" if n % 10 == 1 and n % 100 != 11 else
                "ошибки" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "ошибок")
        note = "; ".join(problems) or ("AST с типами совпал" if positive else f"{n} {word}")
        print(f"{status}  {name:<45} {note}")
        if verbose and not problems and not positive:
            for d in res.errors:
                print(f"        {d}")
    print(f"ИТОГО: {passed}/{len(files)} PASS")
    return 0 if passed == len(files) else 1


# ЭТАП 11. CLI: разобрать аргументы и запустить нужный режим.
#   файл / -e КОД  -> render() и печать;  --tokens -> только лексер;
#   --test         -> snapshot-тесты;     --grammar -> отчёт ЭТАПА 4.
# Код выхода: 0 — без ошибок, 1 — ошибки в программе, 2 — неверные аргументы/файл.
def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python3 main.py",
                                description="Funny: LL(1)-парсер (HW2) + проверка имён и типов (HW3)")
    src = p.add_mutually_exclusive_group()
    src.add_argument("file", nargs="?", help="файл с программой на Funny ('-' — stdin)")
    src.add_argument("-e", "--expr", metavar="CODE", help="текст программы прямо в командной строке")
    src.add_argument("--test", action="store_true", help="прогнать snapshot-тесты из tests/")
    src.add_argument("--grammar", action="store_true", help="FIRST/FOLLOW и проверка LL(1)")
    src.add_argument("--table", nargs="?", const="", metavar="НЕТЕРМИНАЛ",
                     help="таблица предсказаний M[A, a] (целиком или для одного нетерминала)")
    p.add_argument("--update", action="store_true", help="с --test: перезаписать эталоны")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="с --test: показать ошибки и позиции под каждым тестом")
    p.add_argument("--sexp", action="store_true", help="AST S-выражением вместо JSON")
    p.add_argument("--no-pos", action="store_true", help="JSON без позиций")
    p.add_argument("--desugar", action="store_true", help="a[i] = v -> a = store(a, i, v)")
    p.add_argument("--tokens", action="store_true", help="напечатать токены вместо AST")
    p.add_argument("--semantic", action="store_true", help="[HW3] семантический анализ: AST с типами + ошибки")
    p.add_argument("--symbols", action="store_true", help="[HW3] напечатать таблицу символов")
    p.add_argument("--warnings", action="store_true", help="[HW3] показывать и предупреждения")
    p.add_argument("--codes", action="store_true", help="[HW3] показывать коды ошибок: error[E201]")
    p.add_argument("--implicit", action="store_true", help="[HW3] x = e; без var объявляет x (как в HW2)")
    p.add_argument("--report", action="store_true", help="[HW3] один JSON: AST с типами + диагностика")
    p.add_argument("--parse-only", action="store_true", help=argparse.SUPPRESS)   # совместимость
    a = p.parse_args(argv)

    if a.test:
        print("== HW3: тесты со слайдов (tests/pos_*, tests/neg_*) ==")
        rc1 = cmd_test_semantic(a.update, a.verbose)
        print("\n== HW3: дополнительные тесты (tests/extra/) ==")
        rc2 = cmd_test_semantic(a.update, a.verbose, extra=True)
        print("\n== HW2: парсер (tests/parser/) ==")
        rc3 = cmd_test(a.update, a.verbose)
        return rc1 or rc2 or rc3
    if a.grammar:
        from ll1 import load_grammar
        g = load_grammar()
        print(g.report())
        return 1 if g.conflicts else 0
    if a.table is not None:
        from ll1 import load_grammar
        g = load_grammar()
        if a.table and a.table not in g.rules:
            print(f"error: нет нетерминала '{a.table}'. Есть: {', '.join(g.rules)}", file=sys.stderr)
            return 2
        print(g.table_report(a.table or None))
        return 0

    if a.expr is not None:
        text = a.expr
    elif a.file == "-":
        text = sys.stdin.read()
    elif a.file:
        try:
            text = Path(a.file).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"error: cannot read {a.file}: {exc}", file=sys.stderr)
            return 2
    else:
        p.print_help()
        return 2

    if a.tokens:
        lexer = Lexer(text)
        for t in lexer.tokens():
            print(f"{t.line:>4}:{t.col:<4} {t.kind:<10} {t.lexeme!r}")
        for d in lexer.diagnostics:
            print(d, file=sys.stderr)
        return 1 if lexer.diagnostics else 0

    semantic = a.semantic or a.symbols or a.report
    if not semantic or a.desugar:                     # HW2: только парсер
        out, err, ok = render(text, a.sexp, not a.no_pos, a.desugar)
        sys.stdout.write(out)
        sys.stderr.write(err)
        return 0 if ok else 1

    # [HW3] --semantic
    if a.report:
        res = analyze(text, a.implicit)
        print(json.dumps({"ast": to_dict(res.program, not a.no_pos, with_types=True),
                          "diagnostics": [d.to_dict() for d in res.diagnostics],
                          "errors": len(res.errors), "warnings": len(res.warnings)},
                         ensure_ascii=False, indent=2))
        return 0 if res.ok else 1
    if a.symbols:
        res = analyze(text, a.implicit)
        print(res.symbols())
        shown = [d for d in res.diagnostics if a.warnings or d.severity == "error"]
        sys.stderr.write("".join((d.with_code() if a.codes else str(d)) + "\n" for d in shown))
        return 0 if res.ok else 1
    out, err, ok = render_semantic(text, a.sexp, not a.no_pos, a.implicit, a.warnings, a.codes)
    sys.stdout.write(out)
    sys.stderr.write(err)
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:          # вывод обрезан (| head) — это не ошибка
        sys.exit(0)
