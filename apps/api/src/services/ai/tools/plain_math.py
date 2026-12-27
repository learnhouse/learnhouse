r"""Inline formulas written by a model ($\text{CO}_2$, $x^2$).

Plain text fields (quiz options, cards, exercise items) cannot show LaTeX, and
in a paragraph CO₂ as text is easier to edit and search than a formula. So a
short formula becomes ordinary characters when Unicode has them all; the page
converter turns the others into a formula node. Amounts of money ($5 to $10)
are left alone.
"""

from __future__ import annotations

import re

# An opening $ is not followed by a space, a closing one is not preceded by a
# space nor followed by a digit, and neither belongs to a $$ display formula.
FORMULA = re.compile(r"(?<![\\$])\$(?![\s$])([^$\n]{1,300}?)(?<![\s\\$])\$(?![\d$])")
_SIGNS = re.compile(r"\\[A-Za-z%,;:! ]|[\^_]\{?[A-Za-z0-9+\-\\(]")
# $x$, $2x + 1$, $E = mc$: short names and numbers with operators.
_SIMPLE = re.compile(r"-?(?:\d+(?:\.\d+)?)?[A-Za-z]{0,2}(?:\s*[+\-*/=<>]\s*-?(?:\d+(?:\.\d+)?)?[A-Za-z]{0,2})*")

_SUB = dict(zip("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ"))
_SUP = dict(zip("0123456789+-=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ"))
_COMMANDS = {
    "times": "×", "cdot": "·", "div": "÷", "pm": "±", "approx": "≈", "neq": "≠", "ne": "≠", "leq": "≤", "le": "≤",
    "geq": "≥", "ge": "≥", "infty": "∞", "rightarrow": "→", "to": "→", "longrightarrow": "→", "leftarrow": "←",
    "rightleftharpoons": "⇌", "leftrightarrow": "↔", "Rightarrow": "⇒", "degree": "°", "circ": "°", "ldots": "…",
    "dots": "…", "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "theta": "θ", "lambda": "λ",
    "mu": "μ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "omega": "ω", "Delta": "Δ", "Sigma": "Σ",
    "Omega": "Ω", "quad": " ", "left": "", "right": "",
}
_WORDS = re.compile(r"\\(?:text|mathrm|textbf|mathbf|textit|operatorname)\s*\{([^{}\\]*)\}")
_COMMAND = re.compile(r"\\([A-Za-z]+)( ?)")
_SCRIPT = re.compile(r"([\^_])(?:\{([^{}]*)\}|(.))")


def is_formula(content: str) -> bool:
    """Whether the text between two dollar signs is a formula."""
    return bool(_SIGNS.search(content)) or bool(
        re.search(r"[A-Za-z]", content) and _SIMPLE.fullmatch(content)
    )


def as_text(latex: str) -> str | None:
    """The formula in ordinary characters, or None when it needs a real one
    (fractions, roots, indices Unicode has no character for)."""
    s = _WORDS.sub(r"\1", latex)
    unknown = False

    def command(m: re.Match[str]) -> str:
        nonlocal unknown
        if m.group(1) not in _COMMANDS:
            unknown = True
            return ""
        shown = _COMMANDS[m.group(1)]
        # LaTeX drops the space after a command: ΔG, but 5 × 10.
        return shown if shown.isalpha() or not shown else shown + m.group(2)

    s = _COMMAND.sub(command, re.sub(r"\\[,;: ]", " ", s).replace("\\!", "").replace("\\%", "%"))

    def script(m: re.Match[str]) -> str:
        nonlocal unknown
        body = m.group(2) if m.group(2) is not None else m.group(3)
        if m.group(1) == "^" and body == "°":
            return body
        table = _SUP if m.group(1) == "^" else _SUB
        if not body or any(c not in table for c in body):
            unknown = True
            return ""
        return "".join(table[c] for c in body)

    s = _SCRIPT.sub(script, s)
    if unknown or re.search(r"[\\{}^_]", s):
        return None
    return re.sub(r" {2,}", " ", s).strip() or None


def plain_math(text: str, *, escaped: bool = False) -> str:
    """``text`` with the formulas Unicode can write as ordinary characters.
    ``escaped``: the text is JSON source, where a backslash is doubled."""

    def swap(m: re.Match[str]) -> str:
        latex = m.group(1).replace("\\\\", "\\") if escaped else m.group(1)
        shown = as_text(latex) if is_formula(latex) else None
        return shown if shown is not None and not (escaped and '"' in shown) else m.group(0)

    return FORMULA.sub(swap, text) if "$" in text else text
