"""ЭТАП 24 [JVM]. Все тесты финального проекта одной командой (из каталога JVM_Project):

    python3 jvm/run_tests.py            тесты JVM + старые тесты HW3/HW2 и HW4
    python3 jvm/run_tests.py --update   перезаписать эталоны jvm/tests/neg/*.err (проверить глазами!)
"""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True


def main() -> int:
    if "--update" in sys.argv:
        from jvm.tests.test_jvm import TESTS, neg_output
        for f in sorted((TESTS / "neg").glob("*.funny")):
            f.with_suffix(".err").write_text(neg_output(f), encoding="utf-8")
            print(f"updated {f.with_suffix('.err').relative_to(ROOT)}")
        return 0
    print("== JVM: jvm/tests/test_jvm.py ==")
    suite = unittest.defaultTestLoader.loadTestsFromName("jvm.tests.test_jvm")
    ok = unittest.TextTestRunner(verbosity=2 if "-v" in sys.argv else 1).run(suite).wasSuccessful()
    print("\n== HW4: hw4/tests/test_hw4.py ==")
    suite = unittest.defaultTestLoader.loadTestsFromName("hw4.tests.test_hw4")
    ok = unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() and ok
    print("\n== HW2/HW3: run_tests.py ==")
    ok = subprocess.run([sys.executable, "run_tests.py"], cwd=ROOT).returncode == 0 and ok
    print("\nИТОГ: ВСЁ ПРОШЛО" if ok else "\nИТОГ: ЕСТЬ ПАДЕНИЯ")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
