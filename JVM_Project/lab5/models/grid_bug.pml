/* Сгенерировано gen_models.py - не редактировать вручную.
   Вариант: bug
   функция grid; биты: 0=i@3, 1=j@4, 2=m@1, 3=n@0, 4=s@2
   ПАРАМЕТРЫ (модель конечна, неограниченных счётчиков нет):
     участников (процессов-блоков): 7; переменных: 5 (множество IN/tmp: 0..31)
     буферов и каналов: нет; счётчиков: нет; dirty, busy, shrunk: 0/1
    B0 grid_entry: succ=[1] USE={n@0} DEF={i@3,s@2} LFP_IN={m@1,n@0}
    B1 grid_while_cond_1: succ=[2, 6] USE={i@3,n@0} DEF={} LFP_IN={i@3,m@1,n@0,s@2}
    B2 grid_while_body_2: succ=[3] USE={} DEF={j@4} LFP_IN={i@3,m@1,n@0,s@2}
    B3 grid_while_cond_4: succ=[4, 5] USE={j@4,m@1} DEF={} LFP_IN={i@3,j@4,m@1,n@0,s@2}
    B4 grid_while_body_5: succ=[3] USE={i@3,j@4,s@2} DEF={j@4,s@2} LFP_IN={i@3,j@4,m@1,n@0,s@2}
    B5 grid_while_end_6: succ=[1] USE={i@3} DEF={i@3} LFP_IN={i@3,m@1,n@0,s@2}
    B6 grid_while_end_3: succ=[] USE={s@2} DEF={} LFP_IN={s@2}
*/

/* ЭТАП 3. Состояние модели и атомарные высказывания (Promela) */
/* IN - ответ, dirty/busy - протокол; #define - то, о чём говорят формулы. */
byte IN[7];          /* текущее приближение IN[B] */
bool shrunk = false;   /* хоть раз множество потеряло элемент */
bool dirty[7] = true; /* блок надо пересчитать */
bool busy[7];        /* значение прочитано, но ещё не записано */

#define eq0 (IN[0] == (8 | ((IN[1]) & 238)))
#define eq1 (IN[1] == (9 | ((IN[2] | IN[6]) & 255)))
#define eq2 (IN[2] == (0 | ((IN[3]) & 253)))
#define eq3 (IN[3] == (6 | ((IN[4] | IN[5]) & 255)))
#define eq4 (IN[4] == (19 | ((IN[3]) & 237)))
#define eq5 (IN[5] == (1 | ((IN[1]) & 254)))
#define eq6 (IN[6] == (16 | ((0) & 255)))
#define over (((IN[0] & 243) != 0) || ((IN[1] & 226) != 0) || ((IN[2] & 226) != 0) || ((IN[3] & 224) != 0) || ((IN[4] & 224) != 0) || ((IN[5] & 226) != 0) || ((IN[6] & 239) != 0))
#define exact ((IN[0] == 12) && (IN[1] == 29) && (IN[2] == 29) && (IN[3] == 31) && (IN[4] == 31) && (IN[5] == 29) && (IN[6] == 16))
#define done (!dirty[0] && !busy[0] && !dirty[1] && !busy[1] && !dirty[2] && !busy[2] && !dirty[3] && !busy[3] && !dirty[4] && !busy[4] && !dirty[5] && !busy[5] && !dirty[6] && !busy[6])

/* ЭТАП 4. Процессы блоков: шаги READ/WRITE и варианты wl/bug/chaos */
/* Один процесс на блок: прочитать преемников, затем записать IN. */
active proctype B0() {    /* grid_entry */
  byte tmp = 0;
end:
  do
  :: atomic { dirty[0] ->
       busy[0] = true;
       tmp = (8 | ((IN[1]) & 238));
       printf("B0 READ  -> tmp=%d\n", tmp) };
     atomic {
       printf("B0 WRITE IN=%d -> %d\n", IN[0], tmp);
       if
       :: tmp != IN[0] ->
          if :: (IN[0] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
          IN[0] = tmp; skip;
       :: else
       fi;
       dirty[0] = false;   /* ОШИБКА: стирает новое уведомление */
       busy[0] = false; tmp = 0 }
  od
}

active proctype B1() {    /* grid_while_cond_1 */
  byte tmp = 0;
end:
  do
  :: atomic { dirty[1] ->
       busy[1] = true;
       tmp = (9 | ((IN[2] | IN[6]) & 255));
       printf("B1 READ  -> tmp=%d\n", tmp) };
     atomic {
       printf("B1 WRITE IN=%d -> %d\n", IN[1], tmp);
       if
       :: tmp != IN[1] ->
          if :: (IN[1] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
          IN[1] = tmp; dirty[0] = true; dirty[5] = true;
       :: else
       fi;
       dirty[1] = false;   /* ОШИБКА: стирает новое уведомление */
       busy[1] = false; tmp = 0 }
  od
}

active proctype B2() {    /* grid_while_body_2 */
  byte tmp = 0;
end:
  do
  :: atomic { dirty[2] ->
       busy[2] = true;
       tmp = (0 | ((IN[3]) & 253));
       printf("B2 READ  -> tmp=%d\n", tmp) };
     atomic {
       printf("B2 WRITE IN=%d -> %d\n", IN[2], tmp);
       if
       :: tmp != IN[2] ->
          if :: (IN[2] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
          IN[2] = tmp; dirty[1] = true;
       :: else
       fi;
       dirty[2] = false;   /* ОШИБКА: стирает новое уведомление */
       busy[2] = false; tmp = 0 }
  od
}

active proctype B3() {    /* grid_while_cond_4 */
  byte tmp = 0;
end:
  do
  :: atomic { dirty[3] ->
       busy[3] = true;
       tmp = (6 | ((IN[4] | IN[5]) & 255));
       printf("B3 READ  -> tmp=%d\n", tmp) };
     atomic {
       printf("B3 WRITE IN=%d -> %d\n", IN[3], tmp);
       if
       :: tmp != IN[3] ->
          if :: (IN[3] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
          IN[3] = tmp; dirty[2] = true; dirty[4] = true;
       :: else
       fi;
       dirty[3] = false;   /* ОШИБКА: стирает новое уведомление */
       busy[3] = false; tmp = 0 }
  od
}

active proctype B4() {    /* grid_while_body_5 */
  byte tmp = 0;
end:
  do
  :: atomic { dirty[4] ->
       busy[4] = true;
       tmp = (19 | ((IN[3]) & 237));
       printf("B4 READ  -> tmp=%d\n", tmp) };
     atomic {
       printf("B4 WRITE IN=%d -> %d\n", IN[4], tmp);
       if
       :: tmp != IN[4] ->
          if :: (IN[4] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
          IN[4] = tmp; dirty[3] = true;
       :: else
       fi;
       dirty[4] = false;   /* ОШИБКА: стирает новое уведомление */
       busy[4] = false; tmp = 0 }
  od
}

active proctype B5() {    /* grid_while_end_6 */
  byte tmp = 0;
end:
  do
  :: atomic { dirty[5] ->
       busy[5] = true;
       tmp = (1 | ((IN[1]) & 254));
       printf("B5 READ  -> tmp=%d\n", tmp) };
     atomic {
       printf("B5 WRITE IN=%d -> %d\n", IN[5], tmp);
       if
       :: tmp != IN[5] ->
          if :: (IN[5] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
          IN[5] = tmp; dirty[3] = true;
       :: else
       fi;
       dirty[5] = false;   /* ОШИБКА: стирает новое уведомление */
       busy[5] = false; tmp = 0 }
  od
}

active proctype B6() {    /* grid_while_end_3 */
  byte tmp = 0;
end:
  do
  :: atomic { dirty[6] ->
       busy[6] = true;
       tmp = (16 | ((0) & 255));
       printf("B6 READ  -> tmp=%d\n", tmp) };
     atomic {
       printf("B6 WRITE IN=%d -> %d\n", IN[6], tmp);
       if
       :: tmp != IN[6] ->
          if :: (IN[6] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
          IN[6] = tmp; dirty[1] = true;
       :: else
       fi;
       dirty[6] = false;   /* ОШИБКА: стирает новое уведомление */
       busy[6] = false; tmp = 0 }
  od
}

#define consistent (eq0 && eq1 && eq2 && eq3 && eq4 && eq5 && eq6)

/* ЭТАП 5. Спецификации LTL (Promela) */
/* G1-G4 - безопасность, F1-F2 - живость. */
/* G1 «Лишних живых переменных не появляется» - G !over - SAFETY */
ltl sound    { [] !over }
/* G2 «Множества только растут» - G !shrunk - SAFETY */
ltl monotone { [] !shrunk }
/* G3 «Если остановились, ответ точный» - G (done -> exact) - SAFETY */
ltl correct  { [] (done -> exact) }
/* G4 «Остановка окончательна» - G (done -> G done) - SAFETY */
ltl stable   { [] (done -> [] done) }
/* F1 «Алгоритм когда-нибудь завершается» - F done - LIVENESS */
ltl term     { <> done }
/* F2 «Несогласованность когда-нибудь исправят» - G (!consistent -> F consistent) - LIVENESS (response) */
ltl response { [] (!consistent -> <> consistent) }
