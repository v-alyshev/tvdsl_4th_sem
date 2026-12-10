#!/usr/bin/env bash
# Все проверки одной командой:  ./run_all.sh [путь к NuSMV]
# Полный вывод сохраняется в results/run_all.log
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results

NUSMV=${1:-$(command -v NuSMV || echo "$HOME/NuSMV-2.7.1-linux64/bin/NuSMV")}
# Ubuntu 24.04: ссылка libedit.so.0, если она создана в ~/nusmv-lib
[[ -d $HOME/nusmv-lib ]] && export LD_LIBRARY_PATH="$HOME/nusmv-lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

main() {
  echo "### Окружение"
  date '+Дата проверки: %Y-%m-%d %H:%M %Z'
  uname -sr; spin -V; gcc --version | head -1; python3 --version
  if command -v "$NUSMV" >/dev/null; then "$NUSMV" -help 2>&1 | grep -m1 'This is NuSMV' || true; fi
  echo "### 1/6 Генерация моделей"
  python3 -B gen_models.py
  echo "### 2/6 Spin: все свойства, трассы, опции"
  bash run_spin.sh
  echo "### 3/6 Сверка перебором состояний (LTL, CTL)"
  python3 -B check_explicit.py | tee results/explicit_check.txt
  echo "### 4/6 Влияние ошибки на DCE"
  python3 -B demo_dce.py | tee results/demo_dce.txt
  if command -v "$NUSMV" >/dev/null; then
    echo "### 5/6 NuSMV: BDD и BMC (sum_to)"
    bash run_nusmv.sh "$NUSMV"
    echo "### 6/6 A/B: время и память"
    python3 -B measure.py "$NUSMV" results/ab_measure_last.txt
  else
    echo "### 5-6/6 пропущены: NuSMV не найден ($NUSMV). Запуск: ./run_all.sh /путь/к/NuSMV"
  fi
  echo "Готово. Результаты в results/"
}

main 2>&1 | tee results/run_all.log
