"""ЭТАП 18.4 [HW3]. Прогон всех тестов одной командой:  python3 run_tests.py

  1) snapshot-тесты HW3 со слайдов: tests/pos_*.funny (10) и tests/neg_*.funny (12)
     эталоны tests/expected/pos_*.json — аннотированный AST, neg_*.err — ошибки;
  2) дополнительные тесты HW3: tests/extra/ (строки, перегрузки, вывод типов, ...);
  3) snapshot-тесты парсера HW2: tests/parser/;
  4) юнит-тесты: test_checker.py (HW3) и test_parser.py (HW2).
python3 run_tests.py --update — перезаписать эталоны (потом проверить их глазами!).
Код выхода 0 — всё прошло.
"""
import sys
import unittest

import main


def run() -> int:
    update = "--update" in sys.argv
    verbose = "-v" in sys.argv
    rc = main.main(["--test"] + (["--update"] if update else []) + (["-v"] if verbose else []))
    print("\n== юнит-тесты: test_checker.py (HW3) + test_parser.py (HW2) ==")
    suite = unittest.defaultTestLoader.loadTestsFromNames(["test_checker", "test_parser"])
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    ok = rc == 0 and result.wasSuccessful()
    print("\nВСЁ ПРОШЛО" if ok else "\nЕСТЬ ПАДЕНИЯ")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
