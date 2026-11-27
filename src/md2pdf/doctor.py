"""Toolchain diagnostics for md2pdf: preflight checks, ``--doctor``, log triage.

Everything here is best-effort and has no hard dependency on a TeX install:
if ``kpsewhich`` is unavailable the package checks are skipped (and reported
as such by ``--doctor``).
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

# Files the engine / Pandoc's Beamer template always need under XeLaTeX.
# (Guarded optional packages such as microtype are deliberately not listed.)
BASE_TEX_FILES = [
    "beamer.cls",
    "fontspec.sty",
    "unicode-math.sty",
    "upquote.sty",
    "xcolor.sty",
    "graphicx.sty",
    "amsmath.sty",
    "iftex.sty",
    "fontsize.sty",
]

# Open fonts shipped with TeX Live and MiKTeX (Latin Modern, TeX Gyre) or
# widely present on Linux/Windows. The default theme resolves the first one
# that exists, in this order.
DEFAULT_FONT_CHAIN = [
    "Latin Modern Sans",
    "TeX Gyre Heros",
    "Liberation Sans",
    "DejaVu Sans",
]

_USEPACKAGE_RE = re.compile(
    r"\\(?:usepackage|RequirePackage)\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}"
)
_ERROR_RE = re.compile(
    r"^(! (?:LaTeX Error|Package \S+ Error|Font \S+ error|"
    r"Undefined control sequence|Emergency stop|.*not found).*)$",
    re.MULTILINE,
)
_FONT_ERROR_RE = re.compile(r'The font "([^"]+)" cannot be found')


def packages_in_tex(*texts: str) -> list[str]:
    """Return the ``.sty`` file names named by ``\\usepackage`` in ``texts``."""
    seen: list[str] = []
    for text in texts:
        # Ignore commented-out lines.
        text = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("%"))
        for m in _USEPACKAGE_RE.finditer(text):
            for pkg in m.group(1).split(","):
                name = pkg.strip()
                if name and f"{name}.sty" not in seen:
                    seen.append(f"{name}.sty")
    return seen


def missing_tex_files(files: list[str]) -> list[str] | None:
    """Return the entries of ``files`` that ``kpsewhich`` cannot find.

    Returns ``None`` when ``kpsewhich`` is not on ``PATH`` (check skipped).
    """
    kpse = shutil.which("kpsewhich")
    if kpse is None:
        return None
    missing = []
    for f in dict.fromkeys(files):
        r = subprocess.run([kpse, f], capture_output=True, text=True)
        if r.returncode != 0 or not r.stdout.strip():
            missing.append(f)
    return missing


def install_hint(missing: list[str]) -> str:
    """Return a platform-neutral install hint for missing TeX files."""
    names = [m.rsplit(".", 1)[0] for m in missing]
    return (
        "Install the missing TeX packages: "
        f"TeX Live: `tlmgr install {' '.join(names)}`; "
        "Fedora: `dnf install " + " ".join(f"texlive-{n}" for n in names) + "`; "
        "Debian/Ubuntu: `apt install texlive-latex-extra texlive-fonts-extra "
        "texlive-xetex` (or a fuller texlive-* set); "
        "MiKTeX installs missing packages on demand (enable auto-install). "
        "Run `md2pdf --doctor` to re-check."
    )


def preflight(*texts: str) -> str | None:
    """Check TeX packages needed by the preamble; return an error or ``None``."""
    missing = missing_tex_files(BASE_TEX_FILES + packages_in_tex(*texts))
    if missing:
        return (
            "ERROR: required LaTeX files are missing: "
            + ", ".join(missing)
            + ".\n"
            + install_hint(missing)
        )
    return None


def first_error(*logs: str) -> str | None:
    """Return the most actionable one-line cause found in build output/logs."""
    for log in logs:
        m = _FONT_ERROR_RE.search(log)
        if m:
            return (
                f'font "{m.group(1)}" cannot be found by XeLaTeX '
                "(install it, or pick an installed font in the theme; "
                "run `md2pdf --doctor`)"
            )
    for log in logs:
        m = _ERROR_RE.search(log)
        if m:
            return m.group(1).strip()
    return None


def run_xelatex_log(tex: Path, workdir: Path, outdir: Path) -> Path | None:
    """Run xelatex on ``tex`` to capture a ``.log`` in ``outdir``; best-effort."""
    xe = shutil.which("xelatex")
    if xe is None:
        return None
    try:
        subprocess.run(
            [xe, "-interaction=nonstopmode", "-halt-on-error",
             f"-output-directory={outdir}", str(tex)],
            cwd=str(workdir), capture_output=True, timeout=300,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    log = outdir / (tex.stem + ".log")
    return log if log.is_file() else None


def _available_fonts(candidates: list[str]) -> dict[str, bool] | None:
    xe = shutil.which("xelatex")
    if xe is None:
        return None
    lines = "".join(
        r"\IfFontExistsTF{" + c + r"}{\typeout{MD2PDF-FONT-OK " + c
        + r"}}{\typeout{MD2PDF-FONT-NO " + c + "}}\n"
        for c in candidates
    )
    src = (
        "\\documentclass{article}\n\\usepackage{fontspec}\n"
        "\\begin{document}\n" + lines + "\\end{document}\n"
    )
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "f.tex").write_text(src, encoding="utf-8")
        try:
            r = subprocess.run(
                [xe, "-interaction=nonstopmode", "f.tex"],
                cwd=td, capture_output=True, text=True, timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        out = r.stdout or ""
    res = {}
    for c in candidates:
        res[c] = f"MD2PDF-FONT-OK {c}" in out
    return res


def run_doctor() -> int:
    """Print a toolchain report; return 0 if PDFs can be produced, else 1."""
    from .diagrams import _resolve_diagram_binary  # avoid import cycles

    def find_binary(tool: str) -> str | None:
        try:
            return _resolve_diagram_binary("d2" if tool == "d2" else "mermaid")
        except SystemExit:
            return None

    ok = True

    def line(status: str, msg: str) -> None:
        print(f"[{status}] {msg}")

    for tool in ("pandoc", "xelatex", "kpsewhich"):
        path = shutil.which(tool)
        if path:
            line("ok", f"{tool}: {path}")
        else:
            line("FAIL" if tool != "kpsewhich" else "warn", f"{tool}: not found on PATH")
            ok = ok and tool == "kpsewhich"

    missing = missing_tex_files(BASE_TEX_FILES)
    if missing is None:
        line("warn", "kpsewhich missing: LaTeX package check skipped")
    elif missing:
        ok = False
        line("FAIL", "missing LaTeX files: " + ", ".join(missing))
        print("       " + install_hint(missing))
    else:
        line("ok", "required LaTeX packages present")

    # Themes (bundled default) may add more packages; check its preamble too.
    try:
        from .theme import load_theme

        theme = load_theme(name=None, theme_dir=None)
        extra = missing_tex_files(
            packages_in_tex(theme.render_preamble({"title": "x"}))
        )
        if extra:
            ok = False
            line("FAIL", f"theme '{theme.name}' needs: " + ", ".join(extra))
            print("       " + install_hint(extra))
        elif extra is not None:
            line("ok", f"bundled theme '{theme.name}' packages present")
    except SystemExit as exc:  # pragma: no cover - defensive
        line("warn", f"could not load bundled theme: {exc}")

    fonts = _available_fonts(DEFAULT_FONT_CHAIN)
    if fonts is None:
        line("warn", "xelatex missing: font check skipped")
    else:
        found = [f for f, present in fonts.items() if present]
        if found:
            line("ok", f"fonts visible to XeLaTeX: {', '.join(found)} "
                       f"(default theme uses '{found[0]}')")
        else:
            line("warn", "none of the default open fonts "
                         f"({', '.join(DEFAULT_FONT_CHAIN)}) found; "
                         "XeLaTeX will use its built-in default")

    for tool, why in (("d2", "d2 diagrams"), ("mmdr", "mermaid diagrams")):
        path = find_binary(tool)
        if path:
            line("ok", f"{tool}: {path} ({why})")
        else:
            line("info", f"{tool}: not found (only needed for {why})")

    print("\nmd2pdf toolchain OK." if ok else "\nmd2pdf toolchain is incomplete.")
    return 0 if ok else 1
