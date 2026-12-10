#!/usr/bin/env python3
"""Время и пиковая память Spin и NuSMV на одной машине (модели sum_to).

Запуск из lab5:  python3 -B measure.py /путь/к/NuSMV [файл_результата]
Spin: время и память самих запусков pan (сумма времени по 6 свойствам),
без генерации и компиляции. NuSMV: один запуск на файл модели.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROPS = "sound monotone correct stable term response".split()


def run(cmd, cwd):
    start = time.perf_counter()
    process = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _, status, usage = os.wait4(process.pid, 0)
    process.returncode = status
    if status:
        raise SystemExit(f"ошибка запуска: {' '.join(map(str, cmd))}")
    return time.perf_counter() - start, usage.ru_maxrss / 1024      # Linux: КБ -> МБ


def main():
    nusmv = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    rows = ["модель\tинструмент\tвремя_с\tпик_памяти_МБ"]
    for variant in ("wl", "bug", "chaos", "chaos_fair"):
        base = "chaos" if variant == "chaos_fair" else variant
        with tempfile.TemporaryDirectory() as work:
            shutil.copy(HERE / "models" / f"sum_to_{base}.pml", Path(work) / "model.pml")
            run(["spin", "-a", "model.pml"], work)
            run(["gcc", "-O2", "-w", "-o", "pan", "pan.c"], work)
            flags = ["-a", "-m1000000"] + (["-f"] if variant == "chaos_fair" else [])
            results = [run(["./pan", *flags, "-N", p], work) for p in PROPS]
        rows.append(f"sum_to_{variant}\tSpin (6 LTL)\t{sum(t for t, _ in results):.3f}\t"
                    f"{max(m for _, m in results):.1f}")
        if nusmv:
            model = HERE / "models" / f"sum_to_{variant}.smv"
            for name, options in (("NuSMV BDD (LTL+CTL)", ["-dynamic"]),
                                  ("NuSMV BMC k=25 (LTL)", ["-bmc", "-bmc_length", "25"])):
                seconds, memory = run([str(nusmv), *options, str(model)], HERE)
                rows.append(f"sum_to_{variant}\t{name}\t{seconds:.3f}\t{memory:.1f}")
    text = "\n".join(rows) + "\n"
    target = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("results/ab_measure.txt")
    (HERE / target).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
