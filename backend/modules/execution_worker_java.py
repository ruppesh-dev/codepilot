"""Compile-and-run harness for Java candidate solutions (javac + java).

Candidate code must define `public class Solution` with a public static method named
like the entrypoint. Args are JSON-decoded and coerced to the method's parameter types.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

HARNESS = r"""
import java.io.*;
import java.lang.reflect.*;
import java.nio.file.*;
import java.util.*;
import java.util.stream.*;

public class Harness {
  static Object parse(String s) {
    s = s.trim();
    if (s.equals("null")) return null;
    if (s.equals("true")) return Boolean.TRUE;
    if (s.equals("false")) return Boolean.FALSE;
    if (s.startsWith("\"") && s.endsWith("\"")) return unescape(s.substring(1, s.length()-1));
    if (s.startsWith("[") && s.endsWith("]")) {
      List<Object> list = new ArrayList<>();
      String inner = s.substring(1, s.length()-1).trim();
      if (!inner.isEmpty()) for (String part : splitTop(inner)) list.add(parse(part));
      return list.toArray();
    }
    if (s.startsWith("{")) return s;
    if (s.contains(".")) return Double.valueOf(s);
    try { return Integer.valueOf(s); } catch (Exception e) { return Long.valueOf(s); }
  }
  static String unescape(String s) {
    return s.replace("\\\"", "\"").replace("\\\\", "\\").replace("\\n", "\n");
  }
  static List<String> splitTop(String s) {
    List<String> out = new ArrayList<>();
    int depth = 0; boolean inStr = false; StringBuilder cur = new StringBuilder();
    for (int i = 0; i < s.length(); i++) {
      char c = s.charAt(i);
      if (c == '"' && (i == 0 || s.charAt(i-1) != '\\\\')) inStr = !inStr;
      if (!inStr) {
        if (c == '[' || c == '{') depth++;
        if (c == ']' || c == '}') depth--;
        if (c == ',' && depth == 0) { out.add(cur.toString().trim()); cur.setLength(0); continue; }
      }
      cur.append(c);
    }
    if (cur.length() > 0) out.add(cur.toString().trim());
    return out;
  }
  static Object coerce(Object raw, Class<?> type) {
    if (raw == null) return null;
    if (type.isInstance(raw)) return raw;
    if ((type == int.class || type == Integer.class) && raw instanceof Number) return ((Number) raw).intValue();
    if ((type == long.class || type == Long.class) && raw instanceof Number) return ((Number) raw).longValue();
    if ((type == double.class || type == Double.class) && raw instanceof Number) return ((Number) raw).doubleValue();
    if ((type == boolean.class || type == Boolean.class) && raw instanceof Boolean) return raw;
    if (type == String.class) return String.valueOf(raw);
    if (type == int[].class && raw instanceof Object[]) {
      Object[] arr = (Object[]) raw;
      int[] out = new int[arr.length];
      for (int i = 0; i < arr.length; i++) out[i] = ((Number) arr[i]).intValue();
      return out;
    }
    if (type == long[].class && raw instanceof Object[]) {
      Object[] arr = (Object[]) raw;
      long[] out = new long[arr.length];
      for (int i = 0; i < arr.length; i++) out[i] = ((Number) arr[i]).longValue();
      return out;
    }
    if (type == double[].class && raw instanceof Object[]) {
      Object[] arr = (Object[]) raw;
      double[] out = new double[arr.length];
      for (int i = 0; i < arr.length; i++) out[i] = ((Number) arr[i]).doubleValue();
      return out;
    }
    if (type == String[].class && raw instanceof Object[]) {
      Object[] arr = (Object[]) raw;
      String[] out = new String[arr.length];
      for (int i = 0; i < arr.length; i++) out[i] = arr[i] == null ? null : String.valueOf(arr[i]);
      return out;
    }
    if (List.class.isAssignableFrom(type) && raw instanceof Object[]) {
      return new ArrayList<>(Arrays.asList((Object[]) raw));
    }
    if (type == Object[].class && raw instanceof Object[]) return raw;
    return raw;
  }
  static Object[] coerceArgs(Object[] argv, Class<?>[] types) {
    Object[] out = new Object[types.length];
    for (int i = 0; i < types.length; i++) {
      Object raw = i < argv.length ? argv[i] : null;
      out[i] = coerce(raw, types[i]);
    }
    return out;
  }
  static String json(Object v) {
    if (v == null) return "null";
    if (v instanceof Boolean || v instanceof Number) return v.toString();
    if (v instanceof String) return "\"" + ((String)v).replace("\\\\","\\\\\\\\").replace("\"","\\\\\"") + "\"";
    if (v instanceof int[]) {
      int[] a = (int[]) v;
      StringBuilder b = new StringBuilder("[");
      for (int i = 0; i < a.length; i++) { if (i > 0) b.append(','); b.append(a[i]); }
      return b.append(']').toString();
    }
    if (v instanceof long[]) {
      long[] a = (long[]) v;
      StringBuilder b = new StringBuilder("[");
      for (int i = 0; i < a.length; i++) { if (i > 0) b.append(','); b.append(a[i]); }
      return b.append(']').toString();
    }
    if (v instanceof double[]) {
      double[] a = (double[]) v;
      StringBuilder b = new StringBuilder("[");
      for (int i = 0; i < a.length; i++) { if (i > 0) b.append(','); b.append(a[i]); }
      return b.append(']').toString();
    }
    if (v instanceof Object[]) {
      return "[" + Arrays.stream((Object[])v).map(Harness::json).collect(Collectors.joining(",")) + "]";
    }
    if (v instanceof Collection) {
      return "[" + ((Collection<?>)v).stream().map(Harness::json).collect(Collectors.joining(",")) + "]";
    }
    return "\"" + String.valueOf(v).replace("\"","\\\\\"") + "\"";
  }
  public static void main(String[] args) throws Exception {
    String entry = args[0];
    String callsJson = new String(Files.readAllBytes(Paths.get("calls.json")));
    List<Map<String,Object>> results = new ArrayList<>();
    String loadError = null;
    Method method = null;
    try {
      Class<?> cls = Class.forName("Solution");
      for (Method m : cls.getDeclaredMethods()) {
        if (m.getName().equals(entry) && Modifier.isStatic(m.getModifiers())) { method = m; break; }
      }
      if (method == null) loadError = "Entrypoint '" + entry + "' not found as a public static method on Solution.";
      else method.setAccessible(true);
    } catch (Throwable t) {
      loadError = t.toString();
    }
    List<String> callObjs = splitTop(callsJson.trim().substring(1, callsJson.trim().length()-1));
    if (loadError == null) {
      for (String callObj : callObjs) {
        int idIdx = callObj.indexOf("\"id\"");
        int argsIdx = callObj.indexOf("\"args\"");
        String idPart = callObj.substring(idIdx);
        int idColon = idPart.indexOf(':');
        int idComma = idPart.indexOf(',');
        Object id = parse(idPart.substring(idColon+1, idComma > 0 ? idComma : idPart.length()).trim());
        String argsPart = callObj.substring(argsIdx);
        int aColon = argsPart.indexOf(':');
        String argsRaw = argsPart.substring(aColon+1).trim();
        if (argsRaw.endsWith("}")) argsRaw = argsRaw.substring(0, argsRaw.length()-1).trim();
        Object parsed = parse(argsRaw);
        Object[] argv = parsed instanceof Object[] ? (Object[]) parsed : new Object[]{parsed};
        Map<String,Object> row = new LinkedHashMap<>();
        row.put("id", id);
        try {
          Object[] coerced = coerceArgs(argv, method.getParameterTypes());
          Object value = method.invoke(null, coerced);
          row.put("ok", true);
          row.put("value", value);
        } catch (InvocationTargetException ite) {
          row.put("ok", false);
          Throwable c = ite.getCause() == null ? ite : ite.getCause();
          row.put("error", c.toString());
        } catch (Throwable t) {
          row.put("ok", false);
          row.put("error", t.toString());
        }
        results.add(row);
      }
    }
    StringBuilder sb = new StringBuilder();
    sb.append("{\"results\":[");
    for (int i = 0; i < results.size(); i++) {
      Map<String,Object> r = results.get(i);
      if (i > 0) sb.append(',');
      sb.append("{\"id\":").append(json(r.get("id")));
      if (Boolean.TRUE.equals(r.get("ok"))) {
        sb.append(",\"ok\":true,\"value\":").append(json(r.get("value")));
      } else {
        sb.append(",\"ok\":false,\"error\":").append(json(String.valueOf(r.get("error"))));
      }
      sb.append('}');
    }
    sb.append("],\"load_error\":").append(loadError == null ? "null" : json(loadError)).append('}');
    Files.write(Paths.get("results.json"), sb.toString().getBytes("UTF-8"));
  }
}
"""


def java_available() -> bool:
    return bool(shutil.which("javac") and shutil.which("java"))


def run_java(workdir: Path, entrypoint: str, per_test_timeout: int) -> str | None:
    """Compile Solution.java + Harness.java in workdir and run Harness. Returns error string or None."""
    if not java_available():
        return "Java runtime (javac/java) is not installed on this server."
    (workdir / "Harness.java").write_text(HARNESS, encoding="utf-8")
    # Candidate file is solution.java — rename/copy to Solution.java if needed.
    sol = workdir / "solution.java"
    target = workdir / "Solution.java"
    if sol.exists() and not target.exists():
        text = sol.read_text(encoding="utf-8")
        target.write_text(text, encoding="utf-8")
        sol.unlink(missing_ok=True)
    compile_cmd = ["javac", "Solution.java", "Harness.java"]
    try:
        proc = subprocess.run(
            compile_cmd, cwd=workdir, capture_output=True, text=True, timeout=max(10, per_test_timeout * 2),
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"},
        )
    except subprocess.TimeoutExpired:
        return "Java compilation timed out"
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "compile failed").strip()[:800]
        (workdir / "results.json").write_text(
            json.dumps({"results": [], "load_error": f"Compile error: {err}"}), encoding="utf-8",
        )
        return None
    try:
        proc = subprocess.run(
            ["java", "-Xmx256m", "Harness", entrypoint],
            cwd=workdir, capture_output=True, text=True,
            timeout=max(15, per_test_timeout * 8),
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"},
        )
    except subprocess.TimeoutExpired:
        return "Java execution timed out"
    if proc.returncode != 0 and not (workdir / "results.json").exists():
        return (proc.stderr or proc.stdout or f"java exited {proc.returncode}").strip()[:500] or "Java runner failed"
    return None
