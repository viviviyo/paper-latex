#!/usr/bin/env python3
"""lint_tex.py — LaTeX 源码静态检查：抓那些会让编译中断或静默出错的问题。

设计前提：评测环境**不一定**有 TeX 发行版。所以不把「编译成功」当唯一判据，
而是先做静态检查（没有编译器也能跑），有编译器时再补一轮真编译。
每条问题都带 文件 + 行号 + 原因 + 修法，不只是报错文本。
"""
from __future__ import annotations

import re
from pathlib import Path

BEGIN = re.compile(r"\\begin\{(?P<env>[A-Za-z*]+)\}")
END = re.compile(r"\\end\{(?P<env>[A-Za-z*]+)\}")
LABEL = re.compile(r"\\label\{(?P<k>[^}]+)\}")
REF = re.compile(r"\\(?:ref|eqref|autoref|cref|Cref)\{(?P<k>[^}]+)\}")
CITE = re.compile(r"\\cite[a-zA-Z]*\{(?P<k>[^}]+)\}")
INPUT = re.compile(r"\\(?:input|include)\{(?P<f>[^}]+)\}")
GRAPHIC = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{(?P<f>[^}]+)\}")
BIBENTRY = re.compile(r"@(?P<t>[A-Za-z]+)\s*\{\s*(?P<k>[^,\s]+)\s*,")
TABULAR = re.compile(r"\\begin\{(?P<env>tabular\*?|tabularx|longtable)\}(?P<args>(?:\{[^}]*\}){0,2})")
MATH_ENV = re.compile(r"\\(?:begin|end)\{(?:equation|align|gather|multline|eqnarray)\*?\}")


def _strip_comments(line: str) -> str:
    out, i = [], 0
    while i < len(line):
        if line[i] == "\\" and i + 1 < len(line):
            out.append(line[i:i + 2])
            i += 2
            continue
        if line[i] == "%":
            break
        out.append(line[i])
        i += 1
    return "".join(out)


def _brace_delta(text: str) -> tuple[int, int]:
    open_n = close_n = 0
    for ch_line in text.splitlines():
        s = _strip_comments(ch_line)
        s = s.replace("\\{", "").replace("\\}", "")
        open_n += s.count("{")
        close_n += s.count("}")
    return open_n, close_n


def _has_unescaped_char(text: str, char: str) -> bool:
    """Return True when char appears with an even number of preceding backslashes."""
    for i, current in enumerate(text):
        if current != char:
            continue
        backslashes = 0
        j = i - 1
        while j >= 0 and text[j] == "\\":
            backslashes += 1
            j -= 1
        if backslashes % 2 == 0:
            return True
    return False


def lint_file(path: Path) -> list[dict]:
    issues: list[dict] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [{"file": path.name, "line": 0, "severity": "error",
                 "code": "unreadable", "message": "文件读不出来", "fix": "检查编码或权限"}]

    lines = text.splitlines()

    # 1. 括号平衡
    op, cl = _brace_delta(text)
    if op != cl:
        issues.append({"file": path.name, "line": 0, "severity": "error", "code": "brace_unbalanced",
                       "message": f"花括号不平衡：{{ 出现 {op} 次，}} 出现 {cl} 次",
                       "fix": "从报错位置往前找最近一个未闭合的 {，常见于表格与公式"})

    # 2. 环境配对（按行扫描，记录栈）
    stack: list[tuple[str, int]] = []
    for no, raw in enumerate(lines, start=1):
        s = _strip_comments(raw)
        for m in BEGIN.finditer(s):
            stack.append((m.group("env"), no))
        for m in END.finditer(s):
            env = m.group("env")
            if not stack:
                issues.append({"file": path.name, "line": no, "severity": "error",
                               "code": "end_without_begin",
                               "message": f"\\end{{{env}}} 没有对应的 \\begin",
                               "fix": "检查是否漏写 \\begin，或该环境写在了被注释掉的行里"})
                continue
            top_env, top_line = stack.pop()
            if top_env != env:
                issues.append({"file": path.name, "line": no, "severity": "error",
                               "code": "env_mismatch",
                               "message": f"环境交叉：第 {top_line} 行开的 {top_env} 在这里被 {env} 关掉",
                               "fix": "按嵌套顺序补上缺失的 \\end{" + top_env + "}"})
    for env, ln in stack:
        issues.append({"file": path.name, "line": ln, "severity": "error",
                       "code": "env_unclosed",
                       "message": f"\\begin{{{env}}} 没有闭合",
                       "fix": f"在合适位置补 \\end{{{env}}}"})

    # 3. 表格列数与实际 & 数是否一致
    for no, raw in enumerate(lines, start=1):
        s = _strip_comments(raw)
        m = TABULAR.search(s)
        if not m:
            continue
        args = re.findall(r"\{([^}]*)\}", m.group("args") or "")
        # tabular/tabular*：第一个花括号就是列声明；tabularx：第二个才是
        spec = args[-1] if args else ""
        if m.group("env") == "tabularx" and len(args) >= 2:
            spec = args[1]
        ncols = len([c for c in re.sub(r"[^lcrXpmb|@{}]", "", spec) if c in "lcrXpmb"])
        if ncols == 0:
            continue
        for j in range(no, min(no + 80, len(lines))):
            row = _strip_comments(lines[j])
            if "\\end{" + m.group("env") in row:
                break
            if "&" not in row or "\\\\" not in row:
                continue
            got = row.count("&") + 1
            if got != ncols:
                issues.append({"file": path.name, "line": j + 1, "severity": "warning",
                               "code": "table_col_mismatch",
                               "message": f"该行 {got} 列，但与 tabular 声明的 {ncols} 列不符",
                               "fix": "补/删 & 或调整列声明；列数不符会溢出到页边或错位"})

    # 4. 引用与标签
    labels: dict[str, int] = {}
    refs: dict[str, int] = {}
    cites: dict[str, int] = {}
    for no, raw in enumerate(lines, start=1):
        s = _strip_comments(raw)
        for m in LABEL.finditer(s):
            labels.setdefault(m.group("k"), no)
        for m in REF.finditer(s):
            for k in m.group("k").split(","):
                refs.setdefault(k.strip(), no)
        for m in CITE.finditer(s):
            for k in m.group("k").split(","):
                cites.setdefault(k.strip(), no)

    for key, ln in refs.items():
        if key and key not in labels:
            issues.append({"file": path.name, "line": ln, "severity": "error",
                           "code": "undefined_ref",
                           "message": f"\\ref{{{key}}} 找不到对应的 \\label（会编译成 ??）",
                           "fix": f"补 \\label{{{key}}}，或把引用改成已有的标签"})
    for key, ln in labels.items():
        if key not in refs:
            issues.append({"file": path.name, "line": ln, "severity": "warning",
                           "code": "unused_label",
                           "message": f"标签 {key} 定义了但没有被引用",
                           "fix": "确认是否需要在正文引用，或删掉冗余标签"})

    # 5. 未转义的特殊字符（只看正文行，跳过数学、表格与注释）
    # 先算出 tabular 环境占用的行区间：表格里的 & 是列分隔符，不是未转义字符
    tab_lines: set[int] = set()
    _depth, _start = 0, 0
    for no, raw in enumerate(lines, start=1):
        s = _strip_comments(raw)
        if TABULAR.search(s):
            _depth, _start = 1, no
        elif _depth and ("\\end{tabular" in s or "\\end{longtable" in s):
            tab_lines.update(range(_start, no + 1))
            _depth = 0
    for no, raw in enumerate(lines, start=1):
        if MATH_ENV.search(raw) or no in tab_lines:
            continue
        s = _strip_comments(raw)
        if not s.strip():
            continue
        in_math = raw.count("$") >= 2
        is_cmd_line = s.lstrip().startswith("\\") and re.match(
            r"\s*\\(begin|end|label|ref|cite|input|include|includegraphics)\b", s)
        if is_cmd_line:
            continue
        if not in_math:
            for ch, name in (("&", "&"), ("#", "#"), ("_", "_")):
                if _has_unescaped_char(s, ch) and "tabular" not in s:
                    issues.append({"file": path.name, "line": no, "severity": "warning",
                                   "code": "unescaped_char",
                                   "message": f"正文里的 {name} 没有转义（{name} 是 LaTeX 保留字符）",
                                   "fix": f"改成 \\{name}；若是特殊字形可用 \\textunderscore 等"})
        # % 必须单独判：它一出现就把后半行变成注释，_strip_comments 之后已看不到
        if re.search(r"\d\s*%", raw) and "\\%" not in raw:
            issues.append({"file": path.name, "line": no, "severity": "warning",
                           "code": "unescaped_percent",
                           "message": "数字后面的 % 没有转义，会把这行后半部分变成注释",
                           "fix": "改成 \\%（百分号）；若本意是注释，说明文字不该跟 % 连写"})

    # 6. \input / \includegraphics 指向的文件是否存在
    base = path.parent
    for rx, code in ((INPUT, "missing_input"), (GRAPHIC, "missing_graphic")):
        for no, raw in enumerate(lines, start=1):
            s = _strip_comments(raw)
            for m in rx.finditer(s):
                target = m.group("f")
                cand = [base / target, base / (target + ".tex")]
                if rx is GRAPHIC:
                    cand += [base / (target + ext) for ext in (".pdf", ".png", ".jpg", ".eps")]
                if not any(c.is_file() for c in cand):
                    issues.append({"file": path.name, "line": no, "severity": "error", "code": code,
                                   "message": f"引用的文件 {target} 不存在",
                                   "fix": "检查路径与扩展名；相对路径是相对主 .tex 所在目录"})
    return issues


def bib_keys(bib_files: list[Path]) -> set[str]:
    keys: set[str] = set()
    for p in bib_files:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in BIBENTRY.finditer(text):
            if m.group("t").lower() in ("comment", "string", "preamble"):
                continue
            keys.add(m.group("k"))
    return keys


def check_citations(tex_files: list[Path], bib_files: list[Path]) -> list[dict]:
    keys = bib_keys(bib_files)
    issues: list[dict] = []
    for p in tex_files:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for no, raw in enumerate(text.splitlines(), start=1):
            s = _strip_comments(raw)
            for m in CITE.finditer(s):
                for k in m.group("k").split(","):
                    k = k.strip()
                    if k and k != "*" and k not in keys:
                        issues.append({"file": p.name, "line": no, "severity": "error",
                                       "code": "missing_bib_entry",
                                       "message": f"\\cite{{{k}}} 在 .bib 里没有对应条目（会编译成 [?]）",
                                       "fix": f"在 .bib 补上 {k}，或修正引用键名"})
    return issues
