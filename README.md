# paper-latex · LaTeX 检查与修复清单

> 玻尔高校挑战赛 · 郑大分站赛（第一期）赛题 07（写作13｜LaTeX 写作与编译）参赛作品

抓那些会让编译中断、或更糟——**静默出错**（编译"成功"但引用变 `??`、半句话变成注释）的问题。
每条都带文件、行号、原因和修法。

## 前提：环境里不一定有 TeX

所以是两段式，而不是把"编译成功"当唯一判据：

1. **静态检查**：不需要编译器，永远可跑；
2. **真编译**：环境里有 `latexmk`/`pdflatex`/`xelatex`/`lualatex` 才跑，日志错误按行号回填。

`result.json` 的 `compile.attempted` 如实反映跑了没有。**没跑就写没跑。**

## 用法

```bash
python scripts/run_case.py          # /input → /app/output
```

产出 `result.json` 与 `fixes.md`。按 `fixes.md` 改 `.tex`，再跑一次确认错误数归零。

## 实测：一份故意写坏的稿子

输入（节选）：

```latex
As shown in Section~\ref{sec:method}, our method works \cite{smith2020}.
We report 100% accuracy and a measurement of x_y here.
\begin{tabular}{lcc}
A & B & C \\
1 & 2 \\
\end{tabular}
\begin{itemize}
\item one
\end{document}
```

输出：

```
[error]   env_mismatch L14     环境交叉：第 12 行开的 itemize 在这里被 document 关掉
[error]   env_unclosed L2      \begin{document} 没有闭合
[error]   undefined_ref L4     \ref{sec:method} 找不到对应的 \label（会编译成 ??）
[warning] table_col_mismatch L9  该行 2 列，但与 tabular 声明的 3 列不符
[warning] unused_label L3      标签 sec:intro 定义了但没有被引用
[warning] unescaped_percent L5 数字后面的 % 没有转义，会把这行后半部分变成注释
```

三处严重问题里，`undefined_ref` 和 `unescaped_percent` 是**编译不一定报错**的那类——
PDF 照样生成，但引用变成 `??`、半句话消失。静态检查的价值就在这里。

## 检查项

| code | 判据 | 后果 |
| --- | --- | --- |
| `env_unclosed` / `env_mismatch` | `\begin`/`\end` 栈式配对 | 编译中断 |
| `brace_unbalanced` | `{` `}` 计数（跳过 `\{` 与注释） | 编译中断 |
| `undefined_ref` | `\ref` 的键要有对应 `\label` | 静默变 `??` |
| `unused_label` | 标签未被引用 | 冗余 |
| `missing_bib_entry` | `\cite` 键要在 `.bib` 里 | 静默变 `[?]` |
| `table_col_mismatch` | 每行 `&` 数 +1 = 声明列数 | 溢出页边 |
| `unescaped_percent` | 数字后紧跟 `%` | 后半行变注释 |
| `unescaped_char` | 正文未转义 `&` `#` `_` | 报错或丢字符 |
| `missing_input` / `missing_graphic` | 引用文件存在 | 换机器编不过 |

表格里的 `&` 是列分隔符，不会被误报（按 tabular 行区间排除）。

## 交付形态

交 `.tex` 源码与 `.bib`，不交 PDF 或截图。编译产物是中间文件；源码能继续编辑才算"交得可用"。

## 边界

- 静态通过 ≠ 编译通过：版式溢出、字体缺失、宏包冲突只有真编译能暴露，已写进 `uncertainty`。
- 没有 `.bib` 却用了 `\cite`：报 `no_bib` 警告，不假装校对过引用。
- `tikz`、`algorithm2e` 等宏包内部语法不做语义检查。

## 自测

```bash
python tests/test_latex.py     # 16 项，全绿
```

覆盖：正常文件零误报、未定义引用、环境未闭合、表格列数不符、表格内 `&` 不误报、
未转义 `%`、混合转义字符、`\item` 正文保留字符、bib 条目缺失、括号不平衡、
无 `.tex` 诚实失败、无编译器时的降级说明、契约回抄。

## 目录

```
paper-latex/
├── SKILL.md
├── scripts/
│   ├── lint_tex.py     静态检查内核
│   └── run_case.py     入口：静态 + 可选真编译
└── tests/test_latex.py
```

## 依赖

标准库即可。有 TeX 发行版时自动调用 `latexmk`/`pdflatex`。
