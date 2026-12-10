#!/usr/bin/env bash
# Все проверки лабораторной №6 одной командой:  ./run_all.sh
# Нужен python3; z3 желателен (pip install z3-solver), без него VC проверяются только перебором.
# Вывод сохраняется в results/.
set -uo pipefail
cd "$(dirname "$0")"
mkdir -p results

echo "### Окружение" | tee results/env.txt
{ date '+Дата проверки: %Y-%m-%d %H:%M %Z'; python3 --version
  python3 -c "import z3; print('z3', z3.get_version_string())" 2>/dev/null || echo "z3 не установлен"; } | tee -a results/env.txt

echo "### 1/5 VC и вывод wp: programs.funny (ожидается: все VC доказаны)"
python3 -B vcgen.py programs.funny --trace | tee results/vcgen_programs.txt
ok1=${PIPESTATUS[0]}

echo "### 2/5 VC: examples/bad.funny (ожидается: 6 VC опровергнуты)"
python3 -B vcgen.py examples/bad.funny | tee results/vcgen_bad.txt

echo "### 3/5 Прогон на входах: programs.funny (ожидается: 0 нарушений)"
python3 -B check_examples.py programs.funny | tee results/check_programs.txt
ok3=${PIPESTATUS[0]}

echo "### 4/5 Прогон на входах: examples/bad.funny (ловятся только clamp_bug и trap)"
python3 -B check_examples.py examples/bad.funny | tee results/check_bad.txt

echo "### 5/5 Эталон: ручные VC из отчёта против VC генератора (ожидается: все совпали)"
python3 -B test_vcgen.py | tee results/test_vcgen.txt
ok5=${PIPESTATUS[0]}

if [[ $ok1 -eq 0 && $ok3 -eq 0 && $ok5 -eq 0 ]]; then echo "ИТОГ: OK"; else echo "ИТОГ: есть ошибки"; exit 1; fi
