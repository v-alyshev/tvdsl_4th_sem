# Спецификация токенов Funny (из HW1) + REQUIRES/ENSURES для HW2 + типы для HW3.
# Формат: ИМЯ [@skip] = регулярка. Порядок строк = приоритет при равной длине.

FUNCTION  = function
RETURNS   = returns
USES      = uses
WHILE     = while
IF        = if
ELSE      = else
TRUE      = true
FALSE     = false
NOT       = not
AND       = and
OR        = or
ASSERT    = assert
ASSUME    = assume
INVARIANT = invariant
LENGTH    = length
# --- добавлено в HW2 (контракты функции)
REQUIRES  = requires
ENSURES   = ensures
# --- добавлено в HW3 (ЭТАП 13: типы и объявления)
VAR       = var
TYPE      = int|bool|string
ARRAY     = array

IDENT = [A-Za-z_][A-Za-z0-9_]*
INT   = 0|[1-9][0-9]*
# [HW3] строковый литерал: "..." без перевода строки внутри (экранирования нет)
STRING = "[^"\r\n]*"

WS      @skip = [ \t\r\n]+
COMMENT @skip = //[^\r\n]*

OP = ==|!=|<=|>=|<|>|=|\+|-|\*|/|\(|\)|\[|\]|\{|\}|,|;|:
