# Лаба 3 (HW3): семантический анализ

Это HW3 в том виде, как он был сдан. В нём же лексер (лаба 1) и парсер (лаба 2): HW3 их использует.

---

# HW3. Семантический анализ: таблицы символов и проверка типов (язык Funny)

Продолжение HW2: тот же табличный лексер из HW1, тот же LL(1)-парсер на рекурсивном спуске
с режимом паники, те же узлы AST и этапы `ЭТАП 1–12`. Новое для HW3 — `ЭТАП 13–18`.
Чистый Python 3.8+ без внешних зависимостей (проверено на 3.8 и 3.13).
Типы, ограничения, отклонения, выводы и ответы на вопросы защиты — в `REPORT.md`. Описание HW2 — в папке `lab2`.

## Запуск

```bash
python3 main.py demo.funny --semantic          # аннотированный AST (JSON, "type" у каждого выражения) + ошибки
python3 main.py demo.funny --semantic --sexp   # то же S-выражением: (+ x:int 1:int):int
python3 main.py demo_errors.funny --semantic > /dev/null    # только ошибки
python3 main.py prog.funny --semantic --symbols             # таблица символов (дерево областей)
python3 main.py prog.funny --semantic --warnings            # + предупреждения (сокрытие имени, неиспользуемые)
python3 main.py prog.funny --semantic --codes               # + коды ошибок: error[E201]: ...
python3 main.py prog.funny --semantic --report              # один JSON: {"ast", "diagnostics", ...}
python3 main.py prog.funny --semantic --implicit            # x = e; без var объявляет x (как в HW2)
python3 main.py prog.funny                     # без --semantic — только парсер, как в HW2

python3 run_tests.py                           # ВСЕ тесты: снапшоты HW3 + HW2 и юнит-тесты
```

AST печатается в stdout, ошибки в stderr. Код выхода 0, если ошибок нет, иначе 1. Ожидаемый вывод `run_tests.py`:
`22/22`, `26/26`, `36/36`, `Ran 44 tests … OK`, `ВСЁ ПРОШЛО`. Все команды для защиты собраны в `COMMANDS.txt`.

Формат ошибок — со слайда «Диагностика: формат». В скобках может стоять пояснение, как в HW2:

```
$ python3 main.py tests/neg_multiple_errors.funny --semantic > /dev/null
error: use of undeclared 'y' at 2:7
error: cannot assign int to bool at 3:17
error: cannot assign bool to int at 4:12
```

## Структура (слайд «Структура проекта»)

```
HW3_Semantic/
├── README.md              запуск, поддерживаемые конструкции (этот файл)
├── REPORT.md              типы, ограничения, отклонения, выводы, ответы на вопросы защиты
├── grammar.txt            грамматика с типами (EBNF + LL(1)-форма, её читает ll1.py)
├── funny.lex, dfa.json    токены (HW1) + VAR, TYPE, ARRAY, STRING, ':'; таблица ДКА
├── dfa_build.py           конвейер HW1: funny.lex -> НКА -> ДКА -> min ДКА -> dfa.json
├── lexer.py               лексер P02/HW2 + строковые литералы; Diagnostic — общий формат ошибок
├── parser.py              из HW2 + расширение: param: type, type, var, строки, литералы массивов
├── funny_ast.py           узлы AST (+ TypeName, VarDecl, Str, ArrayLit) с полем type, JSON / S-выражения
├── ftypes.py              типы int, bool, string, array<T>, func; unify (Робинсон)
├── symbols.py             Symbol, Scope, SymbolTable (стек областей)
├── semantic.py            SemanticAnalyzer: проверка имён и типов, analyze()
├── errors.py              SemanticError
├── ll1.py                 FIRST/FOLLOW, таблица M, проверка LL(1) (HW2)
├── main.py                CLI с --semantic
├── run_tests.py           прогон всех тестов
├── test_checker.py        юнит-тесты HW3;   test_parser.py — юнит-тесты HW2
├── demo.funny, demo_errors.funny   программы для показа
├── COMMANDS.txt           команды для защиты
├── docs/
│   ├── ff.md              FIRST/FOLLOW и строки таблицы M новой грамматики
│   └── ast_example.json   пример аннотированного AST (tests/pos_call.funny)
└── tests/
    ├── pos_*.funny        10 позитивных (слайд «Позитивные тесты»)
    ├── neg_*.funny        12 негативных (слайд «Негативные тесты»)
    ├── expected/          pos_*.json — эталонные AST с типами, neg_*.err — эталонные ошибки
    ├── extra/             ещё 26 тестов HW3: строки, перегрузки, вывод типов, массивы, ... (*.out)
    └── parser/            36 тестов парсера HW2 с эталонами
```

Имена `types.py` и `ast_nodes.py` со слайда заменены на `ftypes.py` и `funny_ast.py`. Файл `types.py` рядом с
`main.py` перекрыл бы стандартный модуль Python `types` и сломал бы запуск, так же как `ast.py` в HW2.
Подробнее — в `REPORT.md`, раздел «Отклонения».

## Этапы и метки в коде (поиск в PyCharm: Ctrl+Shift+F)

Как в HW1 и HW2, каждая часть кода подписана блоком `# ЭТАП N. …`: что этап делает, что получает на вход,
что выдаёт, и разобран пример. Этапы 1–12 — HW2 (см. `lab2/README.md`), этапы 13–18 — HW3.

| Этап | Что происходит | Где |
|---|---|---|
| ЭТАП 13 | расширение языка: `x: int`, `returns r: int`, `array<T>`, `var`, строки, `[e1, e2]`, `a[i][j]` | `funny.lex`, `grammar.txt`, `lexer.py` (13.1), `parser.py` (13.2, 13.4), `funny_ast.py` (13.3) |
| ЭТАП 14 | типы (14.1), печать типов (14.2), унификация (14.3), `unify` со слайдов (14.4) | `ftypes.py` |
| ЭТАП 15 | таблица символов: `Symbol` (15.1), `Scope` (15.2), печать (15.3), стек `SymbolTable` (15.4) | `symbols.py` |
| ЭТАП 16 | анализ: проход 1 — сигнатуры (16.1), проход 2 — функции (16.2), объявления (16.3), операторы (16.4), выражения (16.5), операторы и вызовы (16.6), вывод типов (16.7), `analyze()` (16.8) | `semantic.py` |
| ЭТАП 17 | диагностика и «фиктивный» тип (17.1) | `lexer.py`, `errors.py`, `semantic.py` |
| ЭТАП 18 | аннотированный AST, CLI `--semantic`, тесты | `funny_ast.py`, `main.py`, `test_checker.py`, `run_tests.py` |

Места, о которых спрашивают на защите (слайды 22–23), помечены `# ВОПРОС ЗАЩИТЫ: …`.
Поиск `ВОПРОС ЗАЩИТЫ` выдаёт их все сразу:

| Поиск | Где |
|---|---|
| `что такое сигнатура` | `semantic.py`, проход 1 |
| `сигнатуры функций собираются` | `semantic.py`, проход 1 |
| `почему стек областей` | `symbols.py`, `SymbolTable` |
| `почему lookup идёт снизу вверх` | `symbols.py`, `SymbolTable.lookup` |
| `без «фиктивного» типа` | `semantic.py`, `check_ident` |
| `фиктивный тип совместим со всем` | `ftypes.py`, унификация |
| `ровно 2 ошибки, а не 5` | `semantic.py`, `overloaded` |
| `где проверяется if` | `semantic.py`, `check_stmt` |
| `требует x : bool` | `semantic.py`, `expect_bool` |
| `array<int> и array<bool>` | `ftypes.py`, унификация массивов |
| `зачем аннотировать AST` | `funny_ast.py` |

Другие метки (из HW2): `ПРИОРИТЕТ` — уровни операторов, `ЗАЩИТА ОТ ЗАЦИКЛИВАНИЯ`, `ТЕСТ` и `ТЕСТ HW3` — группы
юнит-тестов.

## Поддерживаемые типы (слайд «Поддерживаемые типы»)

| Тип | Литерал | Операции |
|---|---|---|
| `int` | `42`, `0` | `+ - * /`, сравнения, унарный `-` |
| `bool` | `true`, `false` | `not and or`, `== !=` |
| `array<T>` | `[1, 2]`, `[]`; параметры | индексация `a[i]`, присваивание `a[i] = v`, `length(a)`, `== !=` |
| `func(...) -> T` | имя функции | вызов |
| `string` (опционально) | `"text"` | `+` (конкатенация), сравнения, `length(s)`, `str(x)` |

Вложенные массивы допустимы: `array<array<int>>` и `m[i][j]`. Короткая запись `int[]` означает то же, что `array<int>`.

## Поддерживаемые конструкции (слайд «Грамматика с аннотациями»)

```
function f(p1: T1, ..., pn: Tn) returns r: T  [requires e]  [ensures e]  { ... }
type     := int | bool | string | array<type>

var x: T = e;   var x = e;   var x: T;   var x;     объявление; тип можно не писать — вывод (бонус)
x = e;   a[i] = e;   a[i][j] = e;                   присваивание (a[i] = e — сахар a = store(a, i, e))
if (e) { ... } else { ... }      while (e) invariant e { ... }
assert e;   assume e;   { ... }                     вложенный блок — новая область видимости
```

Выражения: литералы, имена, `a[i][j]`, `f(args)`, `length(x)`, `str(x)`, `[e1, …]`, `not`, `-`, `* /`, `+ -`,
сравнения, `and`, `or`. Приоритеты — как в HW2. `;` по-прежнему необязательна.
Переменная объявляется только через `var`. Присваивание необъявленной — ошибка `use of undeclared`
(флаг `--implicit` возвращает поведение HW2).

## Что проверяется (слайды «Проверки имён» и «Проверка типов»)

| Проверка | Сообщение |
|---|---|
| повторное объявление | `redeclaration of 'x' at 3:7 (previous declaration at 2:7: ...)` |
| использование до объявления / необъявленное имя | `use of undeclared 'y' at 2:7` |
| неизвестная функция | `unknown function 'foo' at 2:7` |
| неверное число аргументов | `function 'add' expects 2 args, got 1 at 2:35` |
| неверный тип аргумента | `argument 1 of 'add': expected int, got bool at 2:39` |
| присваивание / инициализация | `cannot assign bool to int at 2:3` |
| условия | `if condition must be bool, got int`, `while condition must be bool, got int`, то же для `requires`, `ensures`, `invariant`, `assert`, `assume` |
| индексация | `array index must be int, got bool`, `cannot index int` |
| операторы | `operator '-' requires int, got int and bool` |
| литерал массива | `array elements must have the same type: element 2 is string, expected int` |
| нет аннотации у параметра / результата | `missing type annotation for parameter 'x' (write x: int)` |
| тип не выводится (бонус) | `cannot infer the type of 'x' (add a type annotation, e.g. var x: int)` |

Правила типизации, унификация, стек областей и «фиктивный» тип описаны в `REPORT.md`.

## Тесты

- **Слайды 25–26** (`tests/`): 10 позитивных (`pos_types_ok`, `pos_bool`, `pos_call`, `pos_array`, `pos_nested`,
  `pos_shadowing`, `pos_while`, `pos_requires_ensures`, `pos_mutual_recursion`, `pos_var_infer`) и 12 негативных
  (`neg_undeclared`, `neg_redecl`, `neg_type_mismatch`, `neg_cond_type`, `neg_while_cond`, `neg_wrong_argc`,
  `neg_wrong_arg_type`, `neg_unknown_func`, `neg_array_index`, `neg_not_array`, `neg_multiple_errors` — 3 строки,
  `neg_no_cascade` — 2 строки). Эталоны: `expected/pos_*.json` (AST с типами), `expected/neg_*.err` (ошибки).
- **`tests/extra/`** — ещё 26: строки и `str`, перегрузки, вывод типов (`var x;`, `[]`), массивы массивов,
  области видимости, функции как значения, бесконечный тип, синтаксические ошибки вместе с семантическими и т. д.
- **`tests/parser/`** — 36 тестов парсера HW2, проходят как раньше.
- **`test_checker.py`** — 27 юнит-тестов:
  - примеры со слайдов 19, 21, 23 — дословно;
  - формулировки сообщений;
  - `unify(array<int>, array<bool>)` бросает `SemanticError`;
  - стек областей, два прохода;
  - 22 ошибки с точной позицией;
  - у каждого выражения позитивных тестов есть тип;
  - 600 испорченных программ без падений.
- **`test_parser.py`** — 17 юнит-тестов HW2: LL(1) без конфликтов, совпадение с табличным разбором, 1500 программ,
  сгенерированных уже из новой грамматики.

Раннер снапшотов дополнительно проверяет, что у позитивных тестов 0 ошибок, у негативных — хотя бы одна,
а у каждого сообщения есть позиция `line:col`.
