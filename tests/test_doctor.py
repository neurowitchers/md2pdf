"""Unit tests for the doctor/diagnostics helpers (no toolchain required)."""
from md2pdf import cli, doctor


def test_packages_in_tex_parses_and_skips_comments():
    tex = "\\usepackage[a=b]{tcolorbox, framed}\n% \\usepackage{nope}\n\\RequirePackage{upquote}\n"
    assert doctor.packages_in_tex(tex) == [
        "tcolorbox.sty", "framed.sty", "upquote.sty"
    ]


def test_first_error_prefers_font_and_latex_errors():
    assert "Arial" in doctor.first_error('The font "Arial" cannot be found.')
    log = "x\n! LaTeX Error: File `foo.sty' not found.\ny"
    assert doctor.first_error(log).startswith("! LaTeX Error")
    assert doctor.first_error("all fine") is None


def test_install_hint_lists_packages():
    hint = doctor.install_hint(["tcolorbox.sty"])
    assert "tlmgr install tcolorbox" in hint and "texlive-tcolorbox" in hint


def test_missing_files_none_without_kpsewhich(monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda _: None)
    assert doctor.missing_tex_files(["x.sty"]) is None
    assert doctor.preflight("\\usepackage{x}") is None


def test_default_theme_font_chain_is_open_fonts():
    from md2pdf.theme import load_theme

    pre = load_theme().render_preamble({"title": "T"})
    assert "Arial" not in pre and "Helvetica" not in pre
    assert "\\trysansfont{Latin Modern Sans}" in pre
    assert "\\trysansfont{DejaVu Sans}" in pre


def test_doctor_flag_runs_without_input(capsys):
    assert cli.main(["--doctor"]) in (0, 1)
    assert "pandoc" in capsys.readouterr().out
