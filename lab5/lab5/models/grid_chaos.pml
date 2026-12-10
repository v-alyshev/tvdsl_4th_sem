/* Сгенерировано gen_models.py - не редактировать вручную.
   Вариант: chaos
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

#define eq0 (IN[0] == (8 | ((IN[1]) & 238)))
#define eq1 (IN[1] == (9 | ((IN[2] | IN[6]) & 255)))
#define eq2 (IN[2] == (0 | ((IN[3]) & 253)))
#define eq3 (IN[3] == (6 | ((IN[4] | IN[5]) & 255)))
#define eq4 (IN[4] == (19 | ((IN[3]) & 237)))
#define eq5 (IN[5] == (1 | ((IN[1]) & 254)))
#define eq6 (IN[6] == (16 | ((0) & 255)))
#define over (((IN[0] & 243) != 0) || ((IN[1] & 226) != 0) || ((IN[2] & 226) != 0) || ((IN[3] & 224) != 0) || ((IN[4] & 224) != 0) || ((IN[5] & 226) != 0) || ((IN[6] & 239) != 0))
#define exact ((IN[0] == 12) && (IN[1] == 29) && (IN[2] == 29) && (IN[3] == 31) && (IN[4] == 31) && (IN[5] == 29) && (IN[6] == 16))
#define done (eq0 && eq1 && eq2 && eq3 && eq4 && eq5 && eq6)

/* ЭТАП 4. Процессы блоков: шаги READ/WRITE и варианты wl/bug/chaos */
/* Один процесс на блок: прочитать преемников, затем записать IN. */
active proctype B0() {    /* grid_entry */
  byte tmp = 0;
  do
  :: atomic {
       tmp = (8 | ((IN[1]) & 238));
       if :: (IN[0] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
       printf("B0 recompute: IN=%d -> %d\n", IN[0], tmp);
       IN[0] = tmp; tmp = 0 }
  od
}

active proctype B1() {    /* grid_while_cond_1 */
  byte tmp = 0;
  do
  :: atomic {
       tmp = (9 | ((IN[2] | IN[6]) & 255));
       if :: (IN[1] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
       printf("B1 recompute: IN=%d -> %d\n", IN[1], tmp);
       IN[1] = tmp; tmp = 0 }
  od
}

active proctype B2() {    /* grid_while_body_2 */
  byte tmp = 0;
  do
  :: atomic {
       tmp = (0 | ((IN[3]) & 253));
       if :: (IN[2] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
       printf("B2 recompute: IN=%d -> %d\n", IN[2], tmp);
       IN[2] = tmp; tmp = 0 }
  od
}

active proctype B3() {    /* grid_while_cond_4 */
  byte tmp = 0;
  do
  :: atomic {
       tmp = (6 | ((IN[4] | IN[5]) & 255));
       if :: (IN[3] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
       printf("B3 recompute: IN=%d -> %d\n", IN[3], tmp);
       IN[3] = tmp; tmp = 0 }
  od
}

active proctype B4() {    /* grid_while_body_5 */
  byte tmp = 0;
  do
  :: atomic {
       tmp = (19 | ((IN[3]) & 237));
       if :: (IN[4] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
       printf("B4 recompute: IN=%d -> %d\n", IN[4], tmp);
       IN[4] = tmp; tmp = 0 }
  od
}

active proctype B5() {    /* grid_while_end_6 */
  byte tmp = 0;
  do
  :: atomic {
       tmp = (1 | ((IN[1]) & 254));
       if :: (IN[5] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
       printf("B5 recompute: IN=%d -> %d\n", IN[5], tmp);
       IN[5] = tmp; tmp = 0 }
  od
}

active proctype B6() {    /* grid_while_end_3 */
  byte tmp = 0;
  do
  :: atomic {
       tmp = (16 | ((0) & 255));
       if :: (IN[6] & (255 - tmp)) != 0 -> shrunk = true :: else fi;
       printf("B6 recompute: IN=%d -> %d\n", IN[6], tmp);
       IN[6] = tmp; tmp = 0 }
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
