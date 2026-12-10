#!/usr/bin/env bash
# Все проверки Spin. Требуется: spin, gcc. Запуск: ./run_spin.sh
set -euo pipefail
cd "$(dirname "$0")"
ROOT=$PWD
rm -rf build results/spin
mkdir -p results/spin/logs results/spin/traces
PROPS="sound monotone correct stable term response"
SUMMARY=results/spin/summary.tsv
printf 'instance\tvariant\tfairness\tproperty\tverdict\tstored\tmatched\ttransitions\tdepth\tmemory_MB\ttime_s\n' > "$SUMMARY"

# ЭТАП 9. Сборка верификатора и разбор его вывода
# Что происходит: spin -a порождает pan.c, gcc собирает pan; из лога pan
# берутся вердикт, число состояний, память и время.
# Вход: модель .pml и флаги gcc.
# Выход: исполняемый pan и строка таблицы.
field() { sed -n "$1" "$2" | head -1; }

# row instance variant fairness property log
row() {
  local log=$5 errors verdict
  errors=$(field 's/.*errors: \([0-9]*\).*/\1/p' "$log")
  [[ -n $errors ]] || { echo "pan не завершил проверку: $log" >&2; exit 1; }
  if grep -Eq 'max search depth too small|out of memory' "$log"; then verdict=INCOMPLETE
  elif [[ $errors == 0 ]]; then verdict=true; else verdict=false; fi
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" "$verdict" \
    "$(field 's/^ *\([0-9.e+]*\) states, stored.*/\1/p' "$log")" \
    "$(field 's/^ *\([0-9.e+]*\) states, matched.*/\1/p' "$log")" \
    "$(field 's/^ *\([0-9.e+]*\) transitions.*/\1/p' "$log")" \
    "$(field 's/.*depth reached \([0-9]*\).*/\1/p' "$log")" \
    "$(field 's/^ *\([0-9.]*\)[\t ]*total actual memory usage/\1/p' "$log")" \
    "$(field 's/^pan: elapsed time \([0-9.e+-]*\) seconds/\1/p' "$log")" >> "$SUMMARY"
}

# build dir model.pml [флаги gcc]
build() {
  local dir=$1 model=$2; shift 2
  mkdir -p "$dir"; cp "$model" "$dir/model.pml"
  (cd "$dir" && spin -a model.pml > spin.txt && gcc -O2 -w "$@" -o pan pan.c)
}

# ЭТАП 10. Проверка свойств и сохранение контрпримеров
# Что происходит: каждое свойство проверяется отдельно; при нарушении трасса
# укорачивается (-i) и воспроизводится (spin -t).
# Вход: models/*.pml.
# Выход: summary.tsv, logs/, traces/.
for inst in sum_to grid; do
  for variant in wl bug chaos; do
    dir=build/${inst}_${variant}
    nfair=""; [[ $variant == chaos ]] && nfair=-DNFAIR=3   # 7 процессов в grid
    build "$dir" "models/${inst}_${variant}.pml" $nfair
    for prop in $PROPS; do
      fairs=none; [[ $variant == chaos ]] && fairs="none weak"
      for fair in $fairs; do
        flags="-a -m1000000"; [[ $fair == weak ]] && flags="$flags -f"
        log=$ROOT/results/spin/logs/${inst}_${variant}_${fair}_${prop}.txt
        (cd "$dir" && rm -f model.pml.trail && ./pan $flags -N "$prop" > "$log" 2>&1) || true
        row "$inst" "$variant" "$fair" "$prop" "$log"
        # Контрпример: повторный поиск с укорачиванием (-i) и воспроизведение.
        if grep -q 'errors: [1-9]' "$log"; then
          if [[ $prop == correct ]]; then
            # Safety: поиск в ширину даёт кратчайший контрпример.
            (cd "$dir" && gcc -O2 -w -DBFS -o pan_bfs pan.c && rm -f model.pml.trail \
              && ./pan_bfs -m1000000 -N "$prop" > shorten.txt 2>&1) || true
            cp "$dir/shorten.txt" "$ROOT/results/spin/logs/bfs_${inst}_${variant}_${prop}.txt"
          else
            # Liveness: укорачивание лассо (-i).
            (cd "$dir" && rm -f model.pml.trail && ./pan $flags -i -N "$prop" > shorten.txt 2>&1) || true
          fi
          trace=$ROOT/results/spin/traces/${inst}_${variant}_${prop}.txt
          (cd "$dir" && spin -t -p -g model.pml > "$trace" 2>&1) || true
          nb=$(grep -c '^active proctype' "$dir/model.pml")
          { grep -E '^[[:space:]]*(B[0-9]+ |<<<<<START|spin: trail ends)' "$trace" | sed 's/^ *//'
            if [[ $prop != correct ]] && ! grep -q 'START OF CYCLE' "$trace"; then
              echo "<<<<<START OF CYCLE>>>>> ни один процесс не может сделать шаг: конечное состояние повторяется вечно"
            fi
            echo "Итоговые значения IN:"
            grep -E '^[[:space:]]*IN\[' "$trace" | tail -n "$nb" | sed 's/^[[:space:]]*/  /'
          } > "${trace%.txt}.short.txt"
        fi
      done
    done
  done
done

# ЭТАП 11. Эксперимент с уменьшением состояния
# Что происходит: одно свойство прогоняется с POR, без POR, bitstate, collapse.
# Вход: варианты wl.
# Выход: options.tsv и логи opt_*.
# Эксперимент с уменьшением состояния: свойство correct на верном варианте.
OPTS=results/spin/options.tsv
printf 'instance\tmode\terrors\tstored\ttransitions\tmemory_MB\ttime_s\thash_factor\n' > "$OPTS"
for inst in sum_to grid; do
  for mode in por noreduce bitstate collapse; do
    case $mode in
      por) cflags="" ;;
      noreduce) cflags="-DNOREDUCE" ;;
      bitstate) cflags="-DBITSTATE" ;;
      collapse) cflags="-DCOLLAPSE" ;;
    esac
    dir=build/opt_${inst}_${mode}
    build "$dir" "models/${inst}_wl.pml" $cflags
    log=$ROOT/results/spin/logs/opt_${inst}_${mode}.txt
    (cd "$dir" && ./pan -a -m1000000 -N correct > "$log" 2>&1) || true
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$inst" "$mode" \
      "$(field 's/.*errors: \([0-9]*\).*/\1/p' "$log")" \
      "$(field 's/^ *\([0-9.e+]*\) states, stored.*/\1/p' "$log")" \
      "$(field 's/^ *\([0-9.e+]*\) transitions.*/\1/p' "$log")" \
      "$(field 's/^ *\([0-9.]*\)[\t ]*total actual memory usage/\1/p' "$log")" \
      "$(field 's/^pan: elapsed time \([0-9.e+-]*\) seconds/\1/p' "$log")" \
      "$(field 's/.*hash factor: \([0-9.e+]*\).*/\1/p' "$log")" >> "$OPTS"
  done
done
{ date '+Дата проверки: %Y-%m-%d %H:%M %Z'; uname -sr; spin -V; gcc --version | head -1; } > results/spin/versions.txt
cat "$SUMMARY"; echo; cat "$OPTS"
