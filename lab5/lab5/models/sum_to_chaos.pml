/* Сгенерировано gen_models.py - не редактировать вручную.
   Вариант: chaos
   функция sum_to; биты: 0=i@2, 1=n@0, 2=s@1
   ПАРАМЕТРЫ (модель конечна, неограниченных счётчиков нет):
     участников (процессов-блоков): 4; переменных: 3 (множество IN/tmp: 0..7)
     буферов и каналов: нет; счётчиков: нет; dirty, busy, shrunk: 0/1
    B0 sum_to_entry: succ=[1] USE={n@0} DEF={i@2,s@1} LFP_IN={n@0}
    B1 sum_to_while_cond_1: succ=[2, 3] USE={i@2,n@0} DEF={} LFP_IN={i@2,n@0,s@1}
    B2 sum_to_while_body_2: succ=[1] USE={i@2,s@1} DEF={i@2,s@1} LFP_IN={i@2,n@0,s@1}
    B3 sum_to_while_end_3: succ=[] USE={s@1} DEF={} LFP_IN={s@1}
*/

/* ЭТАП 3. Состояние модели и атомарные высказывания (Promela) */
/* IN - ответ, dirty/busy - протокол; #define - то, о чём говорят формулы. */
byte IN[4];          /* текущее приближение IN[B] */
bool shrunk = false;   /* хоть раз множество потеряло элемент */

#define eq0 (IN[0] == (2 | ((IN[1]) & 250)))
#define eq1 (IN[1] == (3 | ((IN[2] | IN[3]) & 255)))
#define eq2 (IN[2] == (5 | ((IN[1]) & 250)))
#define eq3 (IN[3] == (4 | ((0) & 255)))
#define over (((IN[0] & 253) != 0) || ((IN[1] & 248) != 0) || ((IN[2] & 248) != 0) || ((IN[3] & 251) != 0))
#define exact ((IN[0] == 2) && (IN[1] == 7) && (IN[2] == 7) && (IN[3] == 4))
#define done (eq0 && eq1 && eq2 && eq3)

/* ЭТАП 4. Процессы блоков: шаги READ/WRITE и варианты wl/bug/chaos */
/* Один процесс на блок: прочитать преемников, затем записать IN. */
active proctype B0() {    /* sum_to_entry */
  byte tmp = 0;
  do
  :: atomic {
       tmp = (2 | ((IN[1]) & 250));
       if :: (IN[0] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
       printf("B0 recompute: IN=%d -> %d\n", IN[0], tmp);
       IN[0] = tmp; tmp = 0 }
  od
}

active proctype B1() {    /* sum_to_while_cond_1 */
  byte tmp = 0;
  do
  :: atomic {
       tmp = (3 | ((IN[2] | IN[3]) & 255));
       if :: (IN[1] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
       printf("B1 recompute: IN=%d -> %d\n", IN[1], tmp);
       IN[1] = tmp; tmp = 0 }
  od
}

active proctype B2() {    /* sum_to_while_body_2 */
  byte tmp = 0;
  do
  :: atomic {
       tmp = (5 | ((IN[1]) & 250));
       if :: (IN[2] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
       printf("B2 recompute: IN=%d -> %d\n", IN[2], tmp);
       IN[2] = tmp; tmp = 0 }
  od
}

active proctype B3() {    /* sum_to_while_end_3 */
  byte tmp = 0;
  do
  :: atomic {
       tmp = (4 | ((0) & 255));
       if :: (IN[3] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
       printf("B3 recompute: IN=%d -> %d\n", IN[3], tmp);
       IN[3] = tmp; tmp = 0 }
  od
}

#define consistent (eq0 && eq1 && eq2 && eq3)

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
