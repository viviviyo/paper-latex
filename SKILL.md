---
name: paper-latex
description: LaTeX 源码检查与修复清单——抓会让编译中断或静默出错的问题（环境不配对、\\ref 找不到标签、\\cite 在 .bib 里没条目、表格列数不符、保留字符没转义），每条给出文件行号与修法；环境里有 TeX 时再补一轮真编译并解析日志。当用户要编译 LaTeX 报错、要找 .tex 的问题、要核对引用与参考文献、或要求"别把 PDF 当源码交"时使用。触发词：LaTeX、tex 编译、编译报错、pdflatex、xelatex、参考文献、\cite、\ref、表格溢出、赛题 07。
---

# paper-latex · LaTeX 检查与修复

## 平台评测怎么调用本 Skill（先读这一节）

官方题面（`task.md` 末节 Runtime contract）规定：

> The evaluator installs the actual Skill under **`/skills/weekly-skill`**, then runs official
> DeepSeek Harness on each fixed original case.
> At execution time original input is **`/input/case.json`** and task.md.
> Work under `/app/work`; final actual results and editable artifacts belong under
> **`/app/output`**, including result.json with all original output_contract fields and case_id.

```bash
python scripts/run_case.py            # 默认 /input → /app/output
```

产出 `result.json` + `fixes.md`（逐条修法清单）。按 `fixes.md` 改 `.tex`，再跑一次确认错误数归零。

## 一个必须先讲清的前提

**评测环境不一定装了 TeX。** 所以本 Skill 不把"编译成功"当唯一判据，而是两段：

1. **静态检查**（不需要编译器，永远可跑）：抓那些*一定*会导致编译失败或静默出错的问题；
2. **真编译**（有 `latexmk`/`pdflatex`/`xelatex`/`lualatex` 才跑）：编译日志里的错误按行号回填。

`compile.attempted` 字段如实反映跑了没有。**没跑就写没跑**——拿"静态通过"冒充"编译通过"是最容易翻车的地方。

## 查什么

| 检查 | 判据 | 为什么重要 |
| --- | --- | --- |
| `env_unclosed` / `env_mismatch` | `\begin`/`\end` 栈式配对 | 编译直接中断，报错还常指错行 |
| `brace_unbalanced` | `{` 与 `}` 计数（跳过 `\{` 与注释） | 表格与公式最常见 |
| `undefined_ref` | `\ref`/`\eqref`/`\autoref` 的键必须存在对应 `\label` | 会静默编译成 `??`，PDF 看着"成功" |
| `unused_label` | `\label` 未被引用 | 冗余，提示清理 |
| `missing_bib_entry` | `\cite` 的键必须在 `.bib` 里 | 会静默变成 `[?]` |
| `table_col_mismatch` | 每行 `&` 数 +1 必须等于 tabular 声明列数 | 列数不符会溢出页边或错位 |
| `unescaped_percent` | 数字后紧跟未转义 `%` | 整行后半句变成注释，内容静默消失 |
| `unescaped_char` | 正文里未转义的 `&` `#` `_` | 编译报错或字符丢失 |
| `missing_input` / `missing_graphic` | `\input`、`\includegraphics` 指向的文件存在 | 换机器就编不过 |

表格内的 `&` 是列分隔符，**不会**被误报成未转义字符（按 tabular 行区间排除）。

## 输出

```jsonc
{
  "case_id": "…",
  "status": "ok|partial|failed",
  "main_file": "main.tex",
  "issues": [ { "file": "main.tex", "line": 9, "severity": "warning",
                "code": "table_col_mismatch",
                "message": "该行 2 列，但与 tabular 声明的 3 列不符",
                "fix": "补/删 & 或调整列声明；列数不符会溢出到页边或错位" } ],
  "summary": { "errors": 3, "warnings": 3, "total": 6 },
  "compile": { "attempted": false, "reason": "compiler_unavailable",
               "detail": "当前环境没有 latexmk/pdflatex/…，未做真编译；静态检查结论不能替代编译结果。" },
  "sources": [ { "kind": "tex", "file": "main.tex", "line": 9, "code": "table_col_mismatch" } ],
  "uncertainty": ["…"]
}
```

每条问题都带 `fix`——**只报错不给修法的检查器，等于把活推回给用户**。

## 交付形态

交的是 `.tex` 源码与 `.bib`，不是 PDF 或截图。本 Skill 不会把 PDF 当成果输出：
编译产物属于中间文件，源码可继续编辑才是"交得可用"。

## 边界

- 没有 `.tex`：`failed` 并说明，不猜。
- 没有 `.bib` 但用了 `\cite`：报 `no_bib` 警告，引用键无法核对（不假装校对过）。
- 静态检查通过 ≠ 编译通过：版式溢出、字体缺失、宏包冲突只有真编译能暴露，已在 `uncertainty` 写明。
- 复杂宏包（`tikz`、`algorithm2e`）内部语法不做语义检查。

## 依赖

只用标准库。有 TeX 发行版时会自动调用，没有则跳过编译步骤。

## 自测

```bash
python tests/test_latex.py     # 16 项：环境配对、未定义引用、表格列数、转义、bib 缺失、无编译器降级
```
