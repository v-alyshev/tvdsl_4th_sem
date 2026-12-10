# FIRST / FOLLOW грамматики HW3

Сгенерировано командой `python3 main.py --grammar` по части 2 файла `grammar.txt` (ЭТАП 4, `ll1.py`).
Новые для HW3 нетерминалы: `param`, `type_ann`, `type`, `dims`, `init`, `index_tail`; новые терминалы: `VAR`, `TYPE`, `ARRAY`, `STRING`, `':'`, `'<'`/`'>'` в типе.

```
Нетерминалов: 42, правил: 88, терминалов: 42, клеток M: 358

FIRST:
  program      { FUNCTION }
  functions    { ε FUNCTION }
  function     { FUNCTION }
  params       { ε IDENT }
  params_tail  { ε , }
  param        { IDENT }
  type_ann     { ε : }
  type         { ARRAY TYPE }
  dims         { ε [ }
  requires     { ε REQUIRES }
  ensures      { ε ENSURES }
  block        { { }
  stmts        { ε ASSERT ASSUME IDENT IF VAR WHILE { }
  stmt         { ASSERT ASSUME IDENT IF VAR WHILE { }
  init         { ε = }
  assign_tail  { = [ }
  index_tail   { ε [ }
  semi         { ε ; }
  if_stmt      { IF }
  else_part    { ε ELSE }
  while_stmt   { WHILE }
  invariant    { ε INVARIANT }
  expr         { ( - FALSE IDENT INT LENGTH NOT STRING TRUE [ }
  or_expr      { ( - FALSE IDENT INT LENGTH NOT STRING TRUE [ }
  or_tail      { ε OR }
  and_expr     { ( - FALSE IDENT INT LENGTH NOT STRING TRUE [ }
  and_tail     { ε AND }
  not_expr     { ( - FALSE IDENT INT LENGTH NOT STRING TRUE [ }
  cmp_expr     { ( - FALSE IDENT INT LENGTH STRING TRUE [ }
  cmp_tail     { ε != < <= == > >= }
  cmp_op       { != < <= == > >= }
  add_expr     { ( - FALSE IDENT INT LENGTH STRING TRUE [ }
  add_tail     { ε + - }
  add_op       { + - }
  mul_expr     { ( - FALSE IDENT INT LENGTH STRING TRUE [ }
  mul_tail     { ε * / }
  mul_op       { * / }
  unary        { ( - FALSE IDENT INT LENGTH STRING TRUE [ }
  primary      { ( FALSE IDENT INT LENGTH STRING TRUE [ }
  ident_tail   { ε ( [ }
  args         { ε ( - FALSE IDENT INT LENGTH NOT STRING TRUE [ }
  args_tail    { ε , }

FOLLOW:
  program      {  }
  functions    { EOF }
  function     { EOF FUNCTION }
  params       { ) }
  params_tail  { ) }
  param        { ) , }
  type_ann     { ) , ; = ASSERT ASSUME ENSURES IDENT IF REQUIRES VAR WHILE { } }
  type         { ) , ; = > ASSERT ASSUME ENSURES IDENT IF REQUIRES VAR WHILE { } }
  dims         { ) , ; = > ASSERT ASSUME ENSURES IDENT IF REQUIRES VAR WHILE { } }
  requires     { ENSURES { }
  ensures      { { }
  block        { ASSERT ASSUME ELSE EOF FUNCTION IDENT IF VAR WHILE { } }
  stmts        { } }
  stmt         { ASSERT ASSUME IDENT IF VAR WHILE { } }
  init         { ; ASSERT ASSUME IDENT IF VAR WHILE { } }
  assign_tail  { ; ASSERT ASSUME IDENT IF VAR WHILE { } }
  index_tail   { != ) * + , - / ; < <= = == > >= AND ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  semi         { ASSERT ASSUME IDENT IF VAR WHILE { } }
  if_stmt      { ASSERT ASSUME IDENT IF VAR WHILE { } }
  else_part    { ASSERT ASSUME IDENT IF VAR WHILE { } }
  while_stmt   { ASSERT ASSUME IDENT IF VAR WHILE { } }
  invariant    { { }
  expr         { ) , ; ASSERT ASSUME ENSURES IDENT IF VAR WHILE ] { } }
  or_expr      { ) , ; ASSERT ASSUME ENSURES IDENT IF VAR WHILE ] { } }
  or_tail      { ) , ; ASSERT ASSUME ENSURES IDENT IF VAR WHILE ] { } }
  and_expr     { ) , ; ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  and_tail     { ) , ; ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  not_expr     { ) , ; AND ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  cmp_expr     { ) , ; AND ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  cmp_tail     { ) , ; AND ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  cmp_op       { ( - FALSE IDENT INT LENGTH STRING TRUE [ }
  add_expr     { != ) , ; < <= == > >= AND ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  add_tail     { != ) , ; < <= == > >= AND ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  add_op       { ( - FALSE IDENT INT LENGTH STRING TRUE [ }
  mul_expr     { != ) + , - ; < <= == > >= AND ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  mul_tail     { != ) + , - ; < <= == > >= AND ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  mul_op       { ( - FALSE IDENT INT LENGTH STRING TRUE [ }
  unary        { != ) * + , - / ; < <= == > >= AND ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  primary      { != ) * + , - / ; < <= == > >= AND ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  ident_tail   { != ) * + , - / ; < <= == > >= AND ASSERT ASSUME ENSURES IDENT IF OR VAR WHILE ] { } }
  args         { ) ] }
  args_tail    { ) ] }

Конфликтов LL(1) нет: для каждого A и терминала a в M[A, a] ровно одно правило.
```

Таблица предсказаний для оператора (`python3 main.py --table stmt`):

```
stmt:
  M[stmt, ASSERT]  ->  stmt ::= ASSERT expr semi
  M[stmt, ASSUME]  ->  stmt ::= ASSUME expr semi
  M[stmt, IDENT]   ->  stmt ::= IDENT assign_tail semi
  M[stmt, IF]      ->  stmt ::= if_stmt
  M[stmt, VAR]     ->  stmt ::= VAR IDENT type_ann init semi
  M[stmt, WHILE]   ->  stmt ::= while_stmt
  M[stmt, '{']     ->  stmt ::= block
```

и для типа (`python3 main.py --table type`):

```
type:
  M[type, ARRAY]  ->  type ::= ARRAY '<' type '>' dims
  M[type, TYPE]   ->  type ::= TYPE dims
```
