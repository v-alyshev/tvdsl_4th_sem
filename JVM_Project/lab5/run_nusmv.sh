#!/usr/bin/env bash
# A/B: те же модели в NuSMV (BDD и SAT/BMC). Запуск: ./run_nusmv.sh [путь к NuSMV]
set -euo pipefail
cd "$(dirname "$0")"
NUSMV=${1:-NuSMV}
command -v "$NUSMV" >/dev/null || { echo "NuSMV не найден: $NUSMV" >&2; exit 1; }
# ЭТАП 12. Прогон NuSMV: BDD и SAT/BMC
# Что происходит: каждая модель проверяется BDD-движком и ограниченной
# проверкой BMC (k=25).
# Вход: models/*.smv и путь к NuSMV.
# Выход: results/nusmv/*.txt.
mkdir -p results/nusmv
# grid в NuSMV не досчитывается за разумное время, поэтому по умолчанию только sum_to.
# Запустить и grid:  INSTANCES="sum_to grid" ./run_nusmv.sh /путь/к/NuSMV
for inst in ${INSTANCES:-sum_to}; do
  for variant in wl bug chaos chaos_fair; do
    model=models/${inst}_${variant}.smv
    echo "== $model (BDD: LTL + CTL)"
    { time "$NUSMV" -dynamic "$model" ; } > "results/nusmv/${inst}_${variant}_bdd.txt" 2>&1
    grep -E '^-- specification|^real' "results/nusmv/${inst}_${variant}_bdd.txt" || true
    echo "== $model (SAT/BMC: только LTL, k=25)"
    { time "$NUSMV" -bmc -bmc_length 25 "$model" ; } > "results/nusmv/${inst}_${variant}_bmc.txt" 2>&1
    grep -E '^-- specification|^real' "results/nusmv/${inst}_${variant}_bmc.txt" || true
  done
done
echo "Логи: results/nusmv/"
