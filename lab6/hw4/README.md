# Лабораторная работа №4 — IR, CFG, оптимизации и граф конфликтов

Лабораторная №4 добавлена **поверх готовой HW3**. Файлы `semantic.py`, `funny_ast.py`, `main.py`, `parser.py`, `lexer.py`, `ftypes.py`, исходные тесты и другие файлы HW1–HW3 **не изменяются**. Новые исходники, тесты, примеры и документация находятся в каталоге `hw4/`.

**Платформа:** Python 3.8+; внешние Python-библиотеки не требуются. Рабочий каталог при запуске — **корень проекта `HW3_Semantic/`** (там находится `semantic.py`).

## 1. Быстрый запуск

```bash
# Из корня HW3_Semantic:
python3 -m hw4 hw4/examples/arithmetic.funny \
  --opt=const,algebraic,dce --out hw4/out/arithmetic

# Сравнить выполнение до/после оптимизаций для одинаковых аргументов:
python3 -m hw4 hw4/examples/loop.funny \
  --opt=const,algebraic,dce --out hw4/out/loop --run sum_to --args '[10]' --verify

# По умолчанию оптимизации уже отключены (после совпадёт с до):
python3 -m hw4 hw4/examples/arithmetic.funny --out hw4/out/raw

# Настроить оптимизации по отдельности:
python3 -m hw4 hw4/examples/arithmetic.funny \
  --algebra --dce --cse --out hw4/out/custom

# Проверить лабораторную №4:
python3 -m unittest discover -s hw4/tests -v

# Проверить, что старые этапы не сломались:
python3 run_tests.py
```

Вывод команды с `--opt=const,algebraic,dce` для `arithmetic.funny`:

```text
arithmetic: instructions 24 -> 7, temps 19 -> 4, colors 3 -> 1
artifacts: hw4/out/arithmetic
```

При `--run arithmetic --args '[7]' --verify` результат `22`, проверка `PASS`. Для циклов: `sum_to(10) = 55`.

## 2. Вход и выход

**Вход:** исходный файл `.funny`. Запускается `semantic.analyze(text)` из HW3: лексер → парсер → проверка имён и типов → аннотированный AST. Если HW3 вернула семантические/синтаксические ошибки, лабораторная №4 прерывает генерацию IR (код возврата 1, сообщения ошибок в stderr). Предупреждения HW3 не являются ошибками. Опционально `--implicit` включает неявные объявления HW3.

**Выход:** каталог, переданный в `--out` (по умолчанию `hw4/out`):

| Файл | Содержимое |
|---|---|
| `ir.before.txt`, `ir.after.txt` | читаемый трёхадресный IR до/после оптимизаций |
| `ir.before.json`, `ir.after.json` | типизированное сериализуемое IR, контракт для JVM-кодогенератора |
| `cfg.before.<f>.dot`, `cfg.after.<f>.dot` | CFG функции `f` в формате Graphviz DOT |
| `interference.before.<f>.dot`, `interference.after.<f>.dot` | граф конфликтов временных |
| `interference.before.<f>.txt`, `interference.after.<f>.txt` | вершины, рёбра, назначенные цвета, общее число цветов |
| `liveness.before.<f>.json`, `liveness.after.<f>.json` | множества `live_in` и `live_out` базовых блоков |
| `metrics.json` | число инструкций, временных, блоков, рёбер CFG, рёбер конфликтов, цветов |
| `execution.json` | только с `--run`; результат выполнения и при `--verify` сравнение результатов/изменений аргументов |

`<f>` заменяется именем функции. `--format text|json|both` выбирает форматы текстового/JSON IR (DOT и метрики создаются в любом случае). По умолчанию `both`. DOT можно преобразовать в PNG, если установлен Graphviz:

```bash
dot -Tpng hw4/out/loop/cfg.after.sum_to.dot -o hw4/out/loop/cfg.png
dot -Tpng hw4/out/loop/interference.after.sum_to.dot -o hw4/out/loop/interference.png
```

Готовые **входы + сгенерированные выходы** без запуска находятся в `hw4/examples/expected/{arithmetic,branch,loop,calls_arrays}/`.

## 3. Флаги оптимизаций

| Флаг | По умолчанию | Действие |
|---|---|---|
| `--const-prop` / `--no-const-prop` | выключено | распространение констант внутри блока, вычисление константных выражений, свёртка константного `branch` |
| `--algebra` / `--no-algebra` | выключено | `x+0 → x`, `x*1 → x`, `x*0 → 0`, `x/1 → x`, `""+s → s` и др. |
| `--dce` / `--no-dce` | выключено | удаление мёртвых чистых вычислений/присваиваний с учётом живости на выходах блоков |
| `--cse` / `--no-cse` | выключено | опциональный поиск одинаковых чистых `binop`/`unop` внутри блока, с учётом версий переменных |
| `--opt=const,algebraic,dce,cse` | не задан | включает перечисленные оптимизации (любой набор; названия из слайда 17) |
| `--no-opt` | выключено | принудительно отключает сразу все оптимизации, включая CSE |

**По умолчанию оптимизации выключены**, поэтому `ir.after` равен `ir.before`. Для эффекта используйте, например, `--opt=const,algebraic,dce`. Отдельные положительные/отрицательные флаги можно использовать и поверх `--opt`: `--opt=const,algebraic,dce --no-algebra`. Если указан `--no-opt`, он принудительно выключает всё.

Оптимизации выполняются **без переписывания AST**; создаётся независимая копия исходного IR. `--cse` ограничен блоком и не трогает операции с потенциальными побочными эффектами (`call`, `array_get`, `array_set`, `array_new`). DCE сохраняет деление, чтение элементов массивов, вызовы, проверки и запись элементов массива, даже когда их результат не нужен: эти операции могут выбросить исключение или изменить состояние.

## 4. Формат IR v1 (контракт для JVM)

IR не является AST: он уже содержит вычисления с именованными операндами и **явные переходы**. Одна функция — линейный список инструкций с `label`; первый `label` — вход, `return` — выход.

**Операнд:** `Operand(kind, value, type)`:

- `kind: "const"` — буквальная константа (`value`: JSON int/bool/string);
- `kind: "var"` — пользовательская переменная (`"x@0"`, `"x@3"` — разные символы при затенении), память для параметров, локальных и именованного результата;
- `kind: "temp"` — временная (`"%t1"`, `"%t2"`), виртуальный регистр;
- `type` всегда задан (`int`, `bool`, `string`, `array<int>`, `array<array<int>>` и т. п.); взят из **аннотаций HW3**.

**Инструкция:** `Instruction(op, dst?, args?, operator?, target?, false_target?, callee?, signature?, label?, pos?)`. `pos=[line,col]` сохраняет исходное положение для диагностики. Неиспользуемые поля — `null`, `args` — массив операндов. Список команд:

| `op` | Операция | Вычисление / поля |
|---|---|---|
| `label` | метка начала базового блока | `label` |
| `const` | литерал | `dst = args[0]` |
| `move` | присваивание | `dst = args[0]` |
| `binop` | бинарная операция | `dst = args[0] operator args[1]` (`+`, `-`, `*`, `/`, сравнения) |
| `unop` | унарная операция | `dst = operator args[0]` (`-`, `not`) |
| `call` | вызов | `dst = call callee(args...)`, `signature` — выбранная HW3 перегрузка; встроенные имеют префикс `builtin:` |
| `array_new` | новый массив | `dst = array_new(args...)` в порядке элементов |
| `array_get` | чтение массива | `dst = args[0][args[1]]` |
| `array_set` | запись массива | `args[0][args[1]] = args[2]`, без `dst` |
| `branch` | условный переход | `args[0]` true → `target`, иначе → `false_target` |
| `jump` | безусловный переход | `target` |
| `return` | возврат | вернуть `args[0]` (значение именованной переменной результата HW3) |
| `assert` | проверка времени выполнения | требует `args[0] == true`, иначе ошибка |
| `assume` | допущение | значение выражения вычислено, но не проверяется в интерпретаторе |

Синтаксис текстового IR, например:

```text
function sum_to(n@0:int) -> int:
sum_to_entry:
  %t2 = n@0 >= 0
  assert %t2
  s@1 = const 0 : int
  i@2 = const 0 : int
  jump sum_to_while_cond_1
sum_to_while_cond_1:
  %t5 = i@2 <= n@0
  assert %t5
  %t6 = i@2 < n@0
  branch %t6 ? sum_to_while_body_2 : sum_to_while_end_3
```

Полные тексты и JSON находятся в `hw4/examples/expected/loop/`; сохранённые примеры сгенерированы с `--opt=const,algebraic,dce`. Значения `and`/`or` **ленивые**: генерируются `branch` и блоки, а не немедленно вычисляемый `binop`; это сохраняет short-circuit и побочные эффекты. `if` и `while` тоже переводятся в метки/переходы. Все функции завершаются `return` переменной `returns` из Funny.

**JSON v1:** корень `{"ir_version": 1, "functions": [...]}`. Для функции сохраняются `name`, `params`, `result`, `return_type`, `locals`, `instructions`. `locals` — набор **именованных** переменных, включая параметры и переменную результата, с уникальными именами. Временные извлекаются из команд. Пример отдельной инструкции:

```json
{
  "op": "binop",
  "dst": {"kind": "temp", "value": "%t3", "type": "int"},
  "args": [
    {"kind": "var", "value": "x@0", "type": "int"},
    {"kind": "const", "value": 1, "type": "int"}
  ],
  "operator": "+", "target": null, "false_target": null,
  "callee": null, "signature": null, "label": null, "pos": [2, 7]
}
```

Потребитель может использовать `ModuleIR.from_dict(json.load(file))`, `FunctionIR`, `Instruction`, `Operand` или читать JSON напрямую, без классов AST HW3. На стороне кодогенерации допускается дополнительное назначение JVM local slots и формирование StackMapTable.

## 5. CFG, живость, конфликты

1. `build_cfg(FunctionIR)` делит код по `label` и завершающим переходам, строит `successors` и `predecessors`; отдельные `BasicBlock` не имеют пересекающихся команд.
2. `analyze_liveness(cfg)` решает классические уравнения `OUT[B] = ∪ IN[S]` по преемникам и `IN[B] = USE[B] ∪ (OUT[B] - DEF[B])` до неподвижной точки; дополнительно записывает живость для каждой инструкции.
3. `interference_graph(function, cfg, liveness)` добавляет ребро между одновременно живыми временными, а также между разными JVM-категориями слотов. `var` остаются в отдельных слотах; раскрашиваются только `%t`.
4. Жадная раскраска: порядок по убыванию степени вершины, далее имя; каждой вершине назначается минимальный свободный неотрицательный цвет. Количество цветов — верхняя оценка числа дополнительных слотов JVM под временные (`base + color`, где `base` резервирует параметры/локальные).

Для безопасности будущей JVM-верификации `int` и `bool` могут делить слот (`I`), но типы ссылок разделяются консервативно, если не совпадают. Это повышает число цветов, зато исключает небезопасное склеивание несовместимых типов. Это **подготовка для кодогенератора**, а не готовые классы `.class`.

## 6. Использование как Python API

```python
from semantic import analyze
from hw4.lowering import lower_program
from hw4.cfg import build_cfg
from hw4.optimize import optimize_program, OptimizationOptions
from hw4.liveness import analyze_liveness, interference_graph
from hw4.ir import ModuleIR

source = open("hw4/examples/loop.funny", encoding="utf-8").read()
checked = analyze(source)
assert checked.ok, checked.errors
original = lower_program(checked.program)
optimized = optimize_program(original, OptimizationOptions(
    const_prop=True, algebra=True, dce=True, cse=True))

function = optimized.functions[0]
cfg = build_cfg(function)
liveness = analyze_liveness(cfg)
allocation = interference_graph(function, cfg, liveness)
print(allocation.colors, allocation.color_count)

# Независимый байт-код-генератор сможет прочитать сохранённый JSON:
import json
wire = json.loads(json.dumps(optimized.to_dict()))
roundtrip = ModuleIR.from_dict(wire)
```

Основные файлы: `ir.py` — модель IR; `lowering.py` — HW3 AST→IR; `cfg.py` — CFG; `optimize.py` — оптимизации; `liveness.py` — живость/раскраска; `interpreter.py` — выполнение/сравнение; `__main__.py` — CLI; `tests/test_hw4.py` — тесты.

## 7. Корректность и границы реализации

- **Целые числа:** знаковые JVM `int` с 32-битным переполнением, целочисленное деление с усечением к нулю; деление на 0 не оптимизируется в мёртвый код. Литералы ожидаются в допустимом диапазоне JVM `int` (расширенный разбор литералов не является задачей HW4).
- **Массивы:** мутируемые ссылки (в том числе вложенные); присваивание элемента изменяет исходный массив, не копирует его; `==`/`!=` для массивов — сравнение ссылок, как в JVM. Неиспользуемый `array_get` не удаляется из-за проверки границ.
- **Строки:** `length(string)` и порядок сравнения используют UTF-16, как `String.length()` и `String.compareTo()` в JVM.
- **Контракты:** `requires`, `ensures` и инварианты цикла транслируются в исполняемые `assert`. Инвариант проверяется на входе каждой итерации, в том числе перед завершением цикла. `assume` оставлен отдельным IR-op (условие вычисляется, но проверка не выполняется). Это сознательная политика IR и интерпретатора.
- **Вызовы:** `call` сохраняет выбранную типовую сигнатуру HW3. Рекурсия и `length`/`str` поддерживаются. Существующий HW3 запрещает перегрузку *пользовательских функций с одинаковым именем*; перегрузки операторов и встроенных функций уже разрешены в HW3.
- **Корректность:** тесты сравнивают возвращаемое значение и наблюдаемые изменения массивов. Полной эквивалентности JVM-исполнения пока нет, поскольку emitter `.class` ещё не реализован. Для недоопределённых программ, например чтения неинициализированной переменной (HW3 предупреждает о таком), интерпретатор выбрасывает ошибку; прежде чем передавать в JVM, следует реализовать полноценную проверку definite assignment.
- **CSE и локальность:** CSE опционален и строго ограничен блоком; константы распространяются локально, без глобального межблочного анализа. DCE учитывает живость между блоками для защиты нужных значений; мёртвые достижимо неисполняемые блоки удаляются после свёртки переходов.

Подробный отчёт с измерениями и вопросами защиты — [REPORT.md](REPORT.md).

## 8. Сверка с презентацией HW4_IR.pptx

В `PRESENTATION_CHECK.md` приведён чек-лист требований по слайдам. Важное уточнение: на слайде 14 пример `f(x)` утверждает, что результат всегда `x + 12`, но в приведённом коде стоит `if (x > 0) return r; return 0;`, следовательно, при `x <= 0` результат **0**. В `hw4/examples/presentation_demo.funny` этот пример адаптирован под настоящий синтаксис Funny (переменная `returns` вместо явного `return`), а поведение проверено тестом.
