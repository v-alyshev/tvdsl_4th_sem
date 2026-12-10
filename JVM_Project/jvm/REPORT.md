# JVM Project: отчёт — компилятор Funny для JVM

Финальный проект курса. Язык реализации — Python 3, байт-код пишется напрямую в формате `.class`
(свой эмиттер, без ASM/Jasmin). Компилятор продолжает лабораторные: лексер и парсер (HW1–HW2),
семантика (HW3), TAC/CFG/оптимизации (HW4), генератор VC (lab6). Новый код — каталог `jvm/`,
изменения старых файлов помечены `ЭТАП 19`.

## 1. Что сделано по контрольным точкам

| Требование | Где | Проверка |
|---|---|---|
| **T0.** Лексер/парсер актуального Funny, обессахаривание `a[i] = v` | `lexer.py`, `parser.py` (+ЭТАП 19), `funny_ast.desugar`, `jvm/lowering.py` | `tests/parser/` (36), `Syntax` в `test_jvm.py` |
| **T0.** AST + вывод типов локальных (по первому присваиванию) | `funny_ast.py`, `semantic.py` (ЭТАП 16.7) | `tests/expected/pos_var_infer.json`, `tuples.spread` |
| **T0.** Тесты токенов/AST/обессахаривания, негативные синтаксические | `tests/parser/`, `test_parser.py`, `test_jvm.Syntax` | `python3 run_tests.py` |
| **T1.** Имена/типы, запрет записи в параметры, ошибки с позициями | `semantic.py` (E211, E212), `jvm/compiler.py` (E301, E303) | `jvm/tests/neg/` (10 эталонов) |
| **T1.** TAC + CFG + распространение констант, упрощения, DCE, CSE | `hw4/ir.py`, `hw4/cfg.py`, `hw4/optimize.py` | `hw4/tests/test_hw4.py` (25), дифф `-O0` и с оптимизациями |
| **T1.** Маппинг int / ImmutableIntArray, многозначный возврат через `int[]` | `jvm/codegen.py` (`ModuleABI`) | `test_jvm.Abi` (javap) |
| **T1.** Прототип кодогенерации: выражения, присваивания, if/while | `jvm/codegen.py` | `test_jvm.JvmExecution` |
| **Финал.** Полная генерация: кортежные вызовы, массивы, обновления | `jvm/lowering.py`, `jvm/codegen.py` | 52 эталона + 425×2 случайных вызова |
| **Финал.** CLI: `.funny` → `.class` → запуск | `funnyc`, `jvm/__main__.py`, `runtime/FunnyRun.java` | `test_cli_run` |
| **Финал.** Тесты: корректные, ошибки типов/семантики, исключения JVM | `jvm/tests/test_jvm.py` | `python3 jvm/run_tests.py` |
| **Бонусы** | runtime-asserts, record-ABI, VC→SMT→z3, bool | раздел 9 |

## 2. Конвейер

```
prog.funny
  │ lexer.py (ДКА из HW1)  →  parser.py (LL(1), режим паники)            HW1–HW2 + ЭТАП 19
  ▼
AST ── semantic.analyze(mutable_params=False) ── аннотированный AST       HW3 + ЭТАП 19
  │      имена, типы, вывод типов локальных, кортежи, параметры read-only
  ▼
jvm.compiler.backend_check — что умеет бэкенд: int, bool, int[]          ЭТАП 23.1
  ▼
jvm.lowering — TAC в формате HW4 (функциональные массивы, кортежи)        ЭТАП 20
  ▼
hw4.optimize — const-prop/свёртка, алгебра, CSE, DCE, удаление недостижимых блоков   HW4
  ▼
jvm.codegen + jvm.classfile — prog.class (+ prog$fResult.class)           ЭТАП 21–22
  ▼
java -cp ".:funny-runtime.jar" ...  /  funnyc run                          ЭТАП 23
```

Ошибка на любом этапе печатается в одном формате с HW3 и не даёт создать `.class`:
`error[E211]: cannot assign to parameter 'x' at 3:5 (parameters are read-only; use a local: var t = x;)`.

## 3. Язык: что добавлено к Funny из HW3

Грамматика осталась LL(1) (`python3 main.py --grammar` → «Конфликтов LL(1) нет»), рекурсивный спуск
по-прежнему совпадает с табличным разбором (тест `AgreementWithGrammar`, 3000 мутаций).

| Конструкция | Пример | Правило (`grammar.txt`) |
|---|---|---|
| слово `function` необязательно | `growarray() returns a:int[] { ... }` | `fun_kw ::= 'function' \| ε` |
| несколько результатов | `returns q: int, r: int` | `rets_tail ::= ',' IDENT type_ann rets_tail \| ε` |
| кортежное присваивание | `q, r = divmod(a, b);` | `assign_tail ::= ... \| ',' IDENT tuple_tail '=' expr` |

На верхнем уровне `IDENT` теперь начинает функцию. Поэтому лишний токен после программы
(`... } extra`) даёт ошибку `expected '(' after function name 'extra' ...` вместо прежнего
`unexpected 'extra'`. Это единственный изменённый эталон старых тестов (`neg_06_extra_tokens.err`):
просмотр второго токена (`lexer.peek()`) вернул бы старое сообщение, но парсер перестал бы
совпадать с LL(1)-таблицей.

## 4. Семантика и проверки времени компиляции

Проверки HW3 работают без изменений: необъявленные имена, повторные объявления, типы операторов,
условий, аргументов, индексов, вывод типов `var x;` по первому присваиванию. В режиме компилятора добавлены:

| Код | Проверка | Пример сообщения |
|---|---|---|
| E211 | запись в параметр, в т.ч. в параметр-массив и через кортеж | `cannot modify parameter array 'a' at 4:5 (... copy it first: var b = a; b[i] = v;)` |
| E212 | кортежи: число имён ≠ числу результатов; функция с несколькими результатами в выражении; справа не вызов | `function 'divmod' returns 2 values, but 3 names are assigned at 10:5` |
| E201 | тип компоненты кортежа не совпал | `cannot assign bool to int at 6:8 ('q' receives a result of 'pair')` |
| E301 | тип, которого нет в ABI: `string`, `int[][]`; массив внутри кортежа `int[]` | `type string is not supported by the JVM backend at 2:28` |
| E303 | литерал вне int32 (`-2147483648` допустим) | `integer literal 3000000000 does not fit in JVM int at 4:9` |

Запрет записи в параметры включается параметром `analyze(..., mutable_params=False)`. В старых
лабораторных (HW3–HW6) по умолчанию осталось прежнее поведение: их тесты пишут в параметры.
Тип результата функции с несколькими `returns` — кортеж `TupleT` (`ftypes.py`), например
`func(int, int) -> (int, int)`; хранить кортеж в переменной нельзя, только разобрать.

Предупреждение W304 «чтение до присваивания» в режиме компилятора не выводится: у результатов
и у `var x: T;` есть значение по умолчанию (раздел 6).

## 5. IR и оптимизации

Формат IR — тот же TAC из HW4 (`hw4/ir.py`): `const`, `move`, `binop`, `unop`, `call`, `array_new`,
`array_get`, `branch`, `jump`, `label`, `return`, `assert`, `assume`. Для JVM добавлены
`tuple_new` / `tuple_get` и встроенная `builtin:store`, а `array_set` (запись на месте) больше не
порождается. Оптимизации — из HW4, по умолчанию включены все (`-O0` выключает):

* распространение и свёртка констант (по семантике int32: переполнение, деление с усечением,
  `x / 0` не сворачивается — исключение остаётся);
* алгебраические упрощения `x+0`, `x*1`, `x/1`, `x*0`;
* локальный CSE;
* DCE по живости (межблочный анализ); вызовы, деление, `array_get`, `store` не удаляются —
  у них есть исключения;
* удаление недостижимых блоков (`if (false)`, `while (false)`).

Пример (`arith.consts`): 16 инструкций → одна.

```
до:  %t1 = const 2; %t2 = const 3; %t3 = %t1 * %t2; ... b@2 = move %t9; %t10 = b@2 * b@2 ...
после:  return 0
```

В кодогенераторе есть ещё пип-хол «слияние копии»: пара `%t = a / b; q = move %t`
(где `%t` читается один раз) превращается в `idiv; istore q`.

## 6. Массивы: ImmutableIntArray и функциональное обновление

* Тип `int[]` (то же `array<int>`) — это `LImmutableIntArray;` во всех дескрипторах.
* **Обессахаривание.** `a[i] = v` означает `a = store(a, i, v)` (`funny_ast.desugar`, флаг `--desugar`).
  В IR: `a = call builtin:store(a, i, v)`, на JVM — `aload a; iload i; iload v;
  invokevirtual ImmutableIntArray.with(II)LImmutableIntArray; astore a`. Метод `with` строит **новый**
  массив длины `max(length, i+1)` с нулями в пропусках, поэтому старое значение не меняется:
  `var b = a; b[0] = 99;` — `a` остаётся прежним (тесты `copy_demo`, `copy_keeps_original`).
* **Пример из задания** (`examples/growarray.funny`):

  ```
  0: aconst_null; astore_0                                // пролог (для верификатора)
  2: iconst_0; newarray int; invokestatic ImmutableIntArray.of([I)  ; astore_0   // a = пустой
  9: aload_0; iconst_0; bipush 42; invokevirtual with(II) ; astore_0  // [42]
  17: aload_0; iconst_3; bipush 17; invokevirtual with(II); astore_0  // [42, 0, 0, 17]
  25: aload_0; areturn
  ```

  `./funnyc run jvm/examples/growarray.funny growarray` → `growarray() = [42, 0, 0, 17]`.
* **Инициализация.** В начале каждого вызова все результаты и **все локальные переменные типа `int[]`**
  (в том числе с выведенным типом `var x;` и объявленные во вложенных блоках) получают пустой массив
  `ImmutableIntArray.of(new int[0])` (в байт-коде `iconst_0; newarray int; invokestatic of([I)`).
  Результаты `int`/`bool` получают 0/false, локальная `var x: int;` без инициализатора — 0 в точке объявления.
  Поэтому `var x; if (c > 0) { x = [1, 2, 3]; } n = length(x);` при `c = 0` даёт 0, а не `NullPointerException`.
  Входные параметры приходят от вызывающего и не трогаются.
* **Чтение** `a[i]` → `ImmutableIntArray.get(i)`, `length(a)` → `length()`, литерал `[5, 6, 7]` →
  `ImmutableIntArray.of(new int[]{5, 6, 7})`.
* **Вложенные обновления** `a[i][j] = v` IR умеет (`a = store(a, i, store(a[i], j, v))`), но тип
  `int[][]` в ABI задания не входит — бэкенд выдаёт E301.
* `a == b` для массивов сравнивает ссылки (`if_acmpeq`), как интерпретатор HW4. Сравнение
  содержимого не делается: у `ImmutableIntArray` нет `equals`.

## 7. Многозначный возврат

**Основной вариант (обязательный): `int[]` фиксированной длины, порядок = порядок `returns`.**

```
function divmod(a: int, b: int) returns q: int, r: int      ->  public static int[] divmod(int, int)  (II)[I
  конец функции:  iconst_2; newarray int; dup; iconst_0; iload q; iastore; dup; iconst_1; iload r; iastore; areturn
вызывающий:  q, r = divmod(n, 10);
  iload n; bipush 10; invokestatic divmod(II)[I; astore t;
  aload t; iconst_0; iaload; istore q;   aload t; iconst_1; iaload; istore r
```

В `int[]` помещаются только `int` и `bool` (как 0/1). Если среди результатов есть массив,
компилятор с ABI `int` выдаёт E301 и предлагает `--tuple-abi record`.

**Бонус: record/POJO (`--tuple-abi record`).** Для каждой функции с несколькими результатами
генерируется `public final class prog$fResult` с `public final` полями по именам результатов и
конструктором. Функция возвращает `new prog$fResult(q, r)`, вызывающий читает поля `getfield`.
Так можно вернуть массив вместе с числом (`records.split_sum` → `(evens=[2, 4], total=10)`).

## 8. Кодогенерация

* **Класс и методы.** Модуль `prog.funny` → `public final class prog` (имя можно задать `--class-name`),
  без конструктора и полей. Каждая функция → `public static` метод с тем же именем.
  Версия класса 52 (Java 8). Атрибуты: `SourceFile` и `LineNumberTable`, поэтому в стек-трейсах
  JVM видны строки `.funny`.
* **Типы.** `int` → `I`, `bool` → `Z`, `int[]` → `LImmutableIntArray;`, кортеж → `[I` или `Lprog$fResult;`.
* **Слоты.** Сначала параметры, потом каждая переменная и временная IR — по своему слоту, с одним
  типом на весь метод.
* **Пролог** записывает 0 или `null` во все слоты, кроме параметров. После него тип каждого слота
  известен, а между инструкциями TAC стек операндов пуст. Поэтому кадр `StackMapTable`
  одинаков во всех метках (`full_frame`: все локалы, пустой стек). Кадры ставятся в каждой
  метке IR и во внутренних метках сравнений и проверок. Классы проходят верификатор JVM: все
  тесты загружают их обычным `java`.
* **Инструкции.** Арифметика — `iadd/isub/imul/idiv/ineg`. Сравнение даёт 0/1 через `if_icmpXX`
  (`if_acmpXX` для массивов), результат сохраняется в обеих ветках, чтобы в метке стек был пуст.
  `not` — `iconst_1; ixor`. `and`/`or` вычисляются коротко (ветвления из lowering HW4).
  `branch` → `ifne`/`ifeq` + `goto`; переход на следующую метку не пишется. Вызов —
  `invokestatic prog.f(desc)`. Смещения переходов проставляются вторым проходом.

## 9. Стратегия проверок (компилятор / рантайм)

| Ситуация | Где ловится | Что происходит |
|---|---|---|
| синтаксис, имена, типы, кортежи, запись в параметры, неподдерживаемые типы, литерал вне int32 | компилятор | ошибка с позицией, `.class` не создаётся |
| деление на 0 | JVM | `idiv` бросает `java.lang.ArithmeticException: / by zero` |
| чтение `a[i]` вне `0..length-1` | JVM | `ImmutableIntArray.get` → `ArrayIndexOutOfBoundsException` |
| запись `a[i] = v` при `i < 0` | рантайм-класс | `with` → `ArrayIndexOutOfBoundsException` |
| запись при `i >= length` | — | не ошибка: массив растёт, пропуски — нули |
| переполнение int | — | по модулю 2³² (как в Java), `-2147483648 / -1 = -2147483648` |
| глубокая рекурсия | JVM | `StackOverflowError` |
| `requires/ensures/invariant/assert/assume` | по флагу `--runtime-asserts` | см. бонус ниже |

Выбран вариант «полагаться на JVM»: явных проверок индекса и делителя компилятор не вставляет.
Исключения JVM точнее и бесплатны, когда ошибки нет. Порядок вычисления как в HW4:
слева направо, в `a[i] = v` сначала индексы, потом значение.

## 10. Бонусы

1. **Runtime assert/assume по флагу.** С `--runtime-asserts` lowering вставляет проверки
   `requires` (вход), `invariant` (каждая проверка условия цикла), `assert`, `assume`, `ensures`
   (выход). Нарушение — `java.lang.AssertionError: Funny ensures violated in bad_abs at 14:11`.
   Без флага выражения контрактов **не вычисляются** вовсе: не могут ни упасть, ни замедлить.
   Тесты: `test_runtime_asserts_flag` (9 случаев) и `test_contracts_ignored_without_flag`.
   Верификация (VC) от флага не зависит.
2. **Record/POJO для множественного возврата** (раздел 7). Тесты: `test_record_abi`,
   `Abi.test_record_class` (поля и сигнатуры через `javap`), функции с 2 и 3 результатами.
3. **VC/wp + SMT** (`jvm/verify.py`, `./funnyc verify ...`). VC строит генератор lab6 (wp по AST,
   инварианты, варианты, кванторы `//@`). Каждое VC пишется в файл SMT-LIB
   (`out/smt/<программа>/<функция>_vcN.smt2`: объявления, `(assert (not VC))`, `(check-sat)`,
   `(get-model)`), файл решает внешний `z3 -smt2`: `unsat` → доказано, `sat` → контрпример с моделью.
   Массовая проверка трёх файлов:

   ```
   ./funnyc verify lab6/programs.funny lab6/examples/bad.funny jvm/examples/contracts.funny
     lab6/programs.funny: все 16 VC                             доказано (unsat)
     clamp_bug    VC1 главное: P ==> wp(тело, Q)                КОНТРПРИМЕР: lo=-1, hi=0, x=1
     sum_weak     VC3 while@28: I на выходе даёт Q              КОНТРПРИМЕР: i=0, s=0, n=-5
     div_noterm   VC5 while@42: вариант убывает                 КОНТРПРИМЕР: a=0, q=0, b=0, r=0, V0=0
     ... (ещё 3 в bad.funny)
     bad_abs      VC1 главное: P ==> wp(тело, Q)                КОНТРПРИМЕР: x=-1
     assert_demo  VC1 главное: P ==> wp(тело, Q)                КОНТРПРИМЕР: x=13
   Итог: доказано 40, контрпримеров 8, не решено 0, пропущено 0
   ```

   Функции с вызовами других функций и кортежами пропускаются с пояснением: для wp вызова
   нужен контракт вызываемой функции (модульная верификация), этого в генераторе lab6 нет.
4. **Расширение типов: bool.** `bool` — полноценный тип параметров, результатов и локальных,
   на JVM `boolean` (`Z`), в слотах — int 0/1. Примеры — `examples/bools.funny`, проверка
   дескрипторов `(ZZ)Z` в `Abi.test_class_and_methods`.

## 11. Тесты

`python3 jvm/run_tests.py` запускает всё сразу; итог — `ИТОГ: ВСЁ ПРОШЛО`.

| Группа | Что проверяется | Объём |
|---|---|---|
| эталоны (`CASES`) | арифметика, if/while, рекурсия (в т.ч. взаимная), копирование массивов, запись в пустой массив с проверкой длины и нулей, многозначный возврат, bool, контракты без флага | 54 вызова, с оптимизациями и `-O0`; каждый ещё и сверяется с интерпретатором IR |
| исключения | деление на 0 (в т.ч. в кортежной функции), чтение за границей (±), запись по отрицательному индексу, пустой массив, `StackOverflowError` | 8 |
| дифф | случайные входы (крайние int: ±2³¹, 0, −1), 17 функций: JVM == интерпретатор IR HW4 | 425 × 2 (`-O0` и оптимизации) |
| ABI (javap) | `public final class`, `public static` методы с именами функций, дескрипторы `(II)[I`, `LImmutableIntArray;`, `(ZZ)Z`, `ImmutableIntArray.of([I)` для пустого массива, два `with` в growarray, record-класс | 3 теста |
| контракты | `--runtime-asserts`: requires/ensures/assert/assume нарушены → `AssertionError` с позицией; без флага — нет | 9 + 1 |
| record-ABI | 2 и 3 результата, массив в результате, распаковка у вызывающего | 6 |
| синтаксис (T0) | токены `q, r = f(x)`, функция без `function`, AST нескольких результатов, обессахаривание `b[i] = b[i] + 1`, отсутствие `array_set` в IR, 5 синтаксических ошибок | 6 тестов |
| негативные | синтаксис, типы, запись в параметры, кортежи (число, типы, в выражении), аргументы, имена, индексы, `string`/`int[][]`, литерал вне int32 | 10 эталонов `.err` |
| VC/SMT | lab6/programs.funny — все VC unsat; bad.funny — ≥3 функций sat с моделью; contracts | 3 теста |
| старые | HW2/HW3: 22 + 26 + 36 снапшотов, 44 юнит-теста; HW4: 25; lab5 (`gen_models`, `check_explicit`, `demo_dce`) и lab6 (`run_all.sh`) выдают то же, что раньше | — |

## 12. Ограничения

* В бэкенде нет `string` и многомерных массивов (E301): ABI задания — только `int` и `ImmutableIntArray`.
* Массивы сравниваются по ссылке.
* Пролог инициализирует и те временные, которые после оптимизаций не используются: это несколько
  лишних `iconst_0; istore` на вызов. Сравнение и следующий за ним `branch` не сливаются
  в один `if_icmpXX` (возможный следующий пип-хол).
* VC-генератор не обрабатывает вызовы функций и кортежи (см. бонус 3).
