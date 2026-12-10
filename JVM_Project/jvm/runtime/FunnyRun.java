// ЭТАП 23.3 [JVM]. Исполнитель: вызывает public static метод скомпилированного модуля Funny.
//
//   java -cp "out:funny-runtime.jar:jvm/runtime/classes" FunnyRun growarray growarray
//   java -cp ... FunnyRun Prog sum_to 10        java -cp ... FunnyRun Prog min_arr "[3, 1, 2]"
//
// Аргументы: int -> 5, bool -> true/false, int[] -> [1, 2, 3] (ImmutableIntArray.of).
// Вывод (одна строка, её разбирает python3 -m jvm run):
//   OK <значение>              результат: 17 | true | [42, 0, 0, 17] | (3, 1) | (q=3, r=1)
//   EXCEPTION <класс>: <текст> исключение из программы Funny (деление на 0, индекс, assert)
// Код выхода: 0 — OK, 3 — исключение в программе, 2 — ошибка вызова.
//
// Пакетный режим для тестов (одна JVM на сотни вызовов):  FunnyRun --batch < calls.txt
//   строка входа: Class<TAB>function<TAB>arg1<TAB>arg2...   строка выхода: OK ... | EXCEPTION ... | ERROR ...
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.List;

public final class FunnyRun {
    public static void main(String[] args) throws Exception {
        if (args.length == 1 && args[0].equals("--batch")) {
            java.io.BufferedReader in = new java.io.BufferedReader(
                    new java.io.InputStreamReader(System.in, "UTF-8"));
            String line;
            while ((line = in.readLine()) != null) {
                if (line.isEmpty()) {
                    continue;
                }
                String[] parts = line.split("\t", -1);
                try {
                    System.out.println(call(parts));
                } catch (Exception e) {
                    System.out.println("ERROR " + e);
                }
            }
            return;
        }
        if (args.length < 2) {
            System.err.println("usage: FunnyRun <Class> <function> [args...]");
            System.exit(2);
        }
        String out = call(args);
        System.out.println(out);
        if (out.startsWith("EXCEPTION ")) {
            System.exit(3);
        }
        if (out.startsWith("ERROR ")) {
            System.exit(2);
        }
    }

    static String call(String[] args) throws Exception {
        Class<?> cls = Class.forName(args[0]);
        Method target = null;
        for (Method m : cls.getMethods()) {
            if (m.getName().equals(args[1]) && Modifier.isStatic(m.getModifiers())) {
                target = m;
            }
        }
        if (target == null) {
            return "ERROR no function " + args[1] + " in " + args[0];
        }
        Class<?>[] types = target.getParameterTypes();
        if (types.length != args.length - 2) {
            return "ERROR " + args[1] + " expects " + types.length + " arguments, got " + (args.length - 2);
        }
        Object[] values = new Object[types.length];
        for (int i = 0; i < types.length; i++) {
            values[i] = parse(types[i], args[i + 2].trim());
        }
        try {
            Object result = target.invoke(null, values);
            return "OK " + show(result);
        } catch (InvocationTargetException e) {
            Throwable t = e.getCause();
            return "EXCEPTION " + t.getClass().getName() + ": " + t.getMessage();
        }
    }

    static Object parse(Class<?> type, String text) throws Exception {
        if (type == int.class) {
            return Integer.parseInt(text);
        }
        if (type == boolean.class) {
            if (!text.equals("true") && !text.equals("false")) {
                throw new IllegalArgumentException("expected true/false: " + text);
            }
            return Boolean.parseBoolean(text);
        }
        if (type.getName().equals("ImmutableIntArray")) {
            String body = text.replaceAll("^\\[|\\]$", "").trim();
            List<Integer> xs = new ArrayList<>();
            if (!body.isEmpty()) {
                for (String part : body.split(",")) {
                    xs.add(Integer.parseInt(part.trim()));
                }
            }
            int[] raw = new int[xs.size()];
            for (int i = 0; i < raw.length; i++) {
                raw[i] = xs.get(i);
            }
            return type.getMethod("of", int[].class).invoke(null, (Object) raw);
        }
        throw new IllegalArgumentException("unsupported parameter type " + type);
    }

    static String show(Object v) throws Exception {
        if (v instanceof Integer || v instanceof Boolean) {
            return v.toString();
        }
        if (v instanceof int[]) {                      // кортеж результатов (ABI int[])
            int[] a = (int[]) v;
            StringBuilder sb = new StringBuilder("(");
            for (int i = 0; i < a.length; i++) {
                sb.append(i > 0 ? ", " : "").append(a[i]);
            }
            return sb.append(")").toString();
        }
        if (v != null && v.getClass().getName().equals("ImmutableIntArray")) {
            int n = (Integer) v.getClass().getMethod("length").invoke(v);
            Method get = v.getClass().getMethod("get", int.class);
            StringBuilder sb = new StringBuilder("[");
            for (int i = 0; i < n; i++) {
                sb.append(i > 0 ? ", " : "").append(get.invoke(v, i));
            }
            return sb.append("]").toString();
        }
        if (v != null && v.getClass().getName().endsWith("Result")) {   // record-ABI (бонус)
            StringBuilder sb = new StringBuilder("(");
            boolean first = true;
            for (Field f : v.getClass().getDeclaredFields()) {
                sb.append(first ? "" : ", ").append(f.getName()).append("=").append(show(f.get(v)));
                first = false;
            }
            return sb.append(")").toString();
        }
        return String.valueOf(v);
    }
}
