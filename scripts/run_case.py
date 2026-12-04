#!/usr/bin/env python3
"""run_case.py — LaTeX 写作与编译的评测入口：/input → /app/output/result.json

先静态检查（不需要 TeX 也能跑），环境里有编译器时再真编译一轮并解析日志。
两条路径都如实记录：没有编译器就说没有，不拿"静态通过"冒充"编译通过"。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lint_tex  # noqa: E402

INPUT_ROOTS = ("/input", "/app/input", "/app/work", "/app/data", "/workspace/input", "/workspace")
OUTPUT_ROOTS = ("/app/output", "/app/outputs", "/workspace/outputs")
COMPILERS = ("latexmk", "pdflatex", "xelatex", "lualatex")
LOG_ERR = re.compile(r"^(?:!|l\.\d+)|^! LaTeX Error|^\S+\.tex:\d+:")


def _writable(p: Path) -> bool:
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".w"
        probe.write_text("1", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _pick_input(preferred: Path) -> Path:
    if preferred.is_dir():
        return preferred
    for cand in INPUT_ROOTS:
        d = Path(cand)
        if d.is_dir() and (any(d.glob("**/*.tex")) or any(d.glob("*.json"))):
            return d
    return preferred


def _pick_output(preferred: Path) -> Path:
    if _writable(preferred):
        return preferred
    for cand in OUTPUT_ROOTS:
        d = Path(cand)
        if _writable(d):
            return d
    return preferred


def _load_case(indir: Path) -> tuple[dict, str]:
    for name in ("case.json", "input.json", "task.json"):
        p = indir / name
        if p.is_file():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                return d, str(d.get("case_id") or p.stem)
            except (json.JSONDecodeError, OSError):
                continue
    return {}, "unknown"


def _main_tex(tex_files: list[Path]) -> Path | None:
    for p in tex_files:
        try:
            t = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "\\documentclass" in t and "\\begin{document}" in t:
            return p
    return tex_files[0] if tex_files else None


def _compile(main: Path, workdir: Path) -> dict:
    """有编译器就真跑一轮；没有就如实返回 skipped。"""
    exe = next((c for c in COMPILERS if shutil.which(c)), None)
    if not exe:
        return {"attempted": False, "reason": "compiler_unavailable",
                "detail": "当前环境没有 latexmk/pdflatex/xelatex/lualatex，未做真编译；"
                          "静态检查结论不能替代编译结果。"}
    cmd = {
        "latexmk": [exe, "-pdf", "-interaction=nonstopmode", "-halt-on-error", main.name],
        "pdflatex": [exe, "-interaction=nonstopmode", "-halt-on-error", main.name],
    }.get(exe, [exe, "-interaction=nonstopmode", "-halt-on-error", main.name])
    try:
        proc = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=180)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {"attempted": True, "compiler": exe, "ok": False,
                "detail": f"编译未完成：{exc}"}
    log = proc.stdout + proc.stderr
    errs = [ln for ln in log.splitlines() if LOG_ERR.search(ln)][:20]
    return {
        "attempted": True,
        "compiler": exe,
        "return_code": proc.returncode,
        "ok": proc.returncode == 0,
        "log_errors": errs,
    }


def run(indir: Path, outdir: Path) -> dict:
    case, case_id = _load_case(indir)
    contract = case.get("output_contract") or {}
    if isinstance(contract, list):
        contract = {k: None for k in contract}

    tex_files = sorted(p for p in indir.rglob("*.tex"))
    bib_files = sorted(p for p in indir.rglob("*.bib"))

    if not tex_files:
        res = {"case_id": case_id, "status": "failed",
               "error": "输入目录下没有 .tex 文件，无法做 LaTeX 检查。",
               "uncertainty": ["未找到 .tex；未做猜测性输出。"]}
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        return res

    issues: list[dict] = []
    for p in tex_files:
        issues.extend(lint_tex.lint_file(p))
    if bib_files:
        issues.extend(lint_tex.check_citations(tex_files, bib_files))
    else:
        issues.append({"file": "-", "line": 0, "severity": "warning", "code": "no_bib",
                       "message": "没有 .bib 文件，引用键无法核对",
                       "fix": "提供 .bib 或改用 \\thebibliography 环境"})

    errors = [i for i in issues if i["severity"] == "error"]
    warns = [i for i in issues if i["severity"] != "error"]

    main = _main_tex(tex_files)
    compile_report: dict = {"attempted": False, "reason": "no_main_file"}
    if main:
        # 在临时目录里编译，避免污染输入目录
        with tempfile.TemporaryDirectory() as td:
            for p in list(indir.rglob("*")):
                if p.is_file() and p.suffix.lower() in (".tex", ".bib", ".cls", ".sty"):
                    dst = Path(td) / p.relative_to(indir)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(p.read_bytes())
            for p in list(indir.rglob("*")):
                if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".pdf", ".eps"):
                    rel = p.relative_to(indir)
                    if str(rel.parent) in {".", ""}:
                        (Path(td) / rel.name).write_bytes(p.read_bytes())
            compile_report = _compile(Path(td) / main.name, Path(td))

    uncertainty: list[str] = []
    if not compile_report.get("attempted"):
        uncertainty.append(compile_report.get("detail")
                           or "未尝试编译，静态检查结论仅覆盖可静态判定的问题。")
    if errors:
        uncertainty.append(f"仍有 {len(errors)} 个错误级问题未自动修复，需人工确认后再编译。")

    status = "ok" if not errors else "partial"
    if compile_report.get("attempted") and not compile_report.get("ok"):
        status = "partial"

    res = {
        "case_id": case_id,
        "status": status,
        "files": {"tex": [p.name for p in tex_files], "bib": [p.name for p in bib_files]},
        "main_file": main.name if main else None,
        "issues": issues,
        "summary": {"errors": len(errors), "warnings": len(warns), "total": len(issues)},
        "compile": compile_report,
        "sources": [{"kind": "tex", "file": i["file"], "line": i["line"], "code": i["code"]}
                    for i in issues],
        "uncertainty": uncertainty,
    }
    for k in contract:
        res.setdefault(k, None)
    if contract:
        res["output_contract_echo"] = list(contract.keys())

    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# LaTeX 检查清单", ""]
    for i in issues:
        lines.append(f"- **[{i['severity']}] {i['code']}** {i['file']}:{i['line']} — {i['message']}")
        lines.append(f"  - 修法：{i['fix']}")
    (outdir / "fixes.md").write_text("\n".join(lines), encoding="utf-8")
    return res


def _mirror(outdir: Path, names: tuple[str, ...], roots: tuple[str, ...] | None = None) -> list[str]:
    """把交付物镜像到其余候选输出根。

    平台验收侧实际扫的根是 /app/outputs 与 /workspace/outputs，不是 /app/output。
    只在父目录已存在时启用，避免 Windows 把 /app 解析成 C:/app 到处乱建目录。
    """
    done: list[str] = []
    for cand in (roots if roots is not None else OUTPUT_ROOTS):
        d = Path(cand)
        if d == outdir or not d.parent.exists():
            continue
        try:
            d.mkdir(parents=True, exist_ok=True)
            for n in names:
                src = outdir / n
                if src.is_file():
                    (d / n).write_bytes(src.read_bytes())
            done.append(str(d))
        except OSError:
            continue
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="平台评测入口：/input → /app/output/result.json")
    ap.add_argument("--input", default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    indir = Path(a.input) if a.input else _pick_input(Path("/input"))
    explicit_out = bool(a.out)
    outdir = Path(a.out) if explicit_out else _pick_output(Path("/app/output"))
    res = run(indir, outdir)
    if not explicit_out:
        mirrored = _mirror(outdir, ("result.json", "fixes.md"))
        if mirrored:
            print(f"[镜像] 另存一份到 {', '.join(mirrored)}")
    s = res.get("summary") or {}
    print(f"  输入 {indir}  →  输出 {outdir}")
    print(f"✓ status={res.get('status')}  错误 {s.get('errors')}  警告 {s.get('warnings')}  "
          f"编译 {res.get('compile', {}).get('attempted')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
