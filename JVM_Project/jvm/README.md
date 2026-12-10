# Финальный проект: компилятор Funny → JVM

Каталог `jvm/` лежит в корне `JVM_Project/` рядом с `hw4/`, `lab5/`, `lab6/`. Компилятор собран из
готовых частей курса: лексер и парсер (HW1–HW2), семантика (HW3), TAC/CFG/оптимизации (HW4),
генератор VC (lab6). Новое — кодогенерация в `.class`, раннер и тесты.
Отчёт — [REPORT.md](REPORT.md) (то же в `REPORT_FINAL.docx`).

Нужно: Python 3.8+, JDK 8+ (`java`; `javac` нужен, только если удалить `runtime/classes/FunnyRun.class`).
Для бонуса VC/SMT: `pip install z3-solver` (и, по желанию, бинарник `z3`).

## Команды (из каталога `JVM_Project/`)

```bash
./funnyc run jvm/examples/growarray.funny growarray        # growarray() = [42, 0, 0, 17]
./funnyc run jvm/examples/tuples.funny divmod 17 5         # divmod(17, 5) = (3, 2)
./funnyc run jvm/examples/arith.funny div 1 0              # threw java.lang.ArithmeticException: / by zero
./funnyc run jvm/examples/arrays.funny sum "[4, 5, 6]"     # sum([4, 5, 6]) = 15

./funnyc build jvm/examples/growarray.funny -o out         # out/growarray.class
java -cp "out:jvm/runtime/funny-runtime.jar:jvm/runtime/classes" FunnyRun growarray growarray
                                                           # Windows: ';' вместо ':'
./funnyc check  prog.funny                                 # только диагностика
./funnyc ir     prog.funny                                 # TAC до/после оптимизаций
./funnyc javap  prog.funny                                 # байт-код (javap -c)

# флаги build / run / check / ir / javap
--runtime-asserts         # бонус: requires/ensures/invariant/assert/assume проверяются при выполнении
--tuple-abi record        # бонус: несколько результатов -> класс prog$fResult вместо int[]
-O0                       # без оптимизаций IR
--class-name Main         # имя класса (по умолчанию — имя файла)

./funnyc verify lab6/programs.funny lab6/examples/bad.funny jvm/examples/contracts.funny
                          # бонус: VC (wp) -> .smt2 -> z3: unsat = доказано, sat = контрпример

python3 jvm/run_tests.py            # все тесты: JVM + HW4 + HW2/HW3  ->  ИТОГ: ВСЁ ПРОШЛО
python3 jvm/run_tests.py --update   # перезаписать эталоны jvm/tests/neg/*.err
```

`./funnyc` — то же, что `python3 -m jvm`. Коды выхода: 0 — успех, 1 — ошибки компиляции,
3 — исключение в программе на JVM, 2 — прочее.

## Файлы

| Файл | Что внутри |
|---|---|
| `lowering.py` | ЭТАП 20: AST → TAC (формат HW4): функциональные массивы, значения по умолчанию, кортежи, контракты по флагу |
| `classfile.py` | ЭТАП 21: запись `.class` вручную: пул констант, методы, `StackMapTable`, `LineNumberTable` |
| `codegen.py` | ЭТАП 22: TAC → байт-код: слоты, пролог, инструкции, переходы, кадры, record-классы |
| `compiler.py` | ЭТАП 23: конвейер, ограничения бэкенда (E301, E303) |
| `__main__.py` | ЭТАП 23.2: CLI `funnyc` (build / run / check / ir / javap / verify) |
| `runtime/funny-runtime.jar` | выданный `ImmutableIntArray` |
| `runtime/FunnyRun.java` (+ `classes/`) | ЭТАП 23.3: раннер — вызвать функцию, напечатать результат или исключение |
| `verify.py` | ЭТАП 25, бонус: VC из lab6 → SMT-LIB → z3, массовая проверка |
| `examples/*.funny` | 8 программ: пример из задания, арифметика, if/while/рекурсия, массивы, кортежи, bool, контракты, record |
| `tests/test_jvm.py` | ЭТАП 24: тесты (эталоны, исключения, дифф с интерпретатором, ABI, контракты, синтаксис, негативные, VC/SMT) |
| `tests/neg/*.funny` + `.err` | 10 негативных программ с эталонной диагностикой |
| `tests/syntax/*.funny` | новые конструкции для тестов разбора |

Изменения в старых файлах (всё помечено `ЭТАП 19`): `parser.py`, `funny_ast.py`, `grammar.txt`,
`ftypes.py` (тип-кортеж), `semantic.py` (кортежи, параметры только для чтения), `hw4/interpreter.py`
(`store`, `tuple_new`, `tuple_get`), один эталон `tests/parser/expected/neg_06_extra_tokens.err`.
Старые команды и тесты HW2–HW6 работают как раньше.
