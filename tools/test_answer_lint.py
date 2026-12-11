"""Hand-made answers for tools/answer_lint.py: clean, wall of text, mixed.

Run: manos/.venv/bin/python3 -m pytest -q tools/test_answer_lint.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import answer_lint as al  # noqa: E402

CLEAN = """El diagnóstico de la sesión terminó y el fallo era un token vencido.

## Qué encontramos

El token del proveedor había expirado. El cliente devolvió error 401 en cada llamada.

## Qué hicimos

Renovamos el token y reiniciamos el cliente. Las llamadas responden con normalidad.

## Siguiente paso

Falta revisar la rotación automática de tokens. ¿Lo agendo para el lunes?
"""

WALL = """La sesión se revisó completa y aquí está todo lo que encontramos durante el análisis.

```
$ pytest -q
=========== test session starts ===========
collected 42 items
..........
================== 42 passed in 3.21s ==================
```

Y entonces seguimos con el análisis de los logs que se fueron acumulando durante toda la tarde y encontramos que el servidor de tokens respondió con errores intermitentes que no se registraban bien en el panel de control pero que sí se podían ver si mirábamos los archivos crudos del sistema con mucha paciencia y sin ninguna herramienta automática que hiciera el trabajo por nosotros.
El equipo de plataforma dijo que el problema ya estaba resuelto. Pero nadie verificó que el token nuevo funcionara en producción. Después hubo que revisar los permisos de acceso que cambiaron sin avisar. Nadie sabía quién los había modificado. El monitoreo no alertó nada porque la alerta estaba desconfigurada. Eso sí, el cliente volvió a responder al final de la tarde.

En resumen el reporte quedó incompleto y desordenado. Faltan los datos de consumo por hora. También faltan las métricas de latencia del gateway. No hay conclusiones ni próximos pasos claros. El archivo final nunca se guardó en el repositorio. Cualquiera que lo lea hoy no va a entender qué pasó.
"""

MIXED = """El resultado final está listo y lo puedes revisar en el informe de abajo.

The output was shown above in the tool call result. The test suite passed and everything is green now.

Corrimos los tests y todo quedó bien en el ambiente de pruebas. See above for the details del proceso.

## Siguiente paso

Queda revisar los logs del lunes con el equipo de plataforma.
"""


def test_clean_answer_passes_all_sources():
    row = al.lint_answer(CLEAN, between_messages=["STEP 1/3", "STEP 2/3", "STEP 3/3"])
    assert al.detect_language(CLEAN) == "es"
    assert row["main_first"] is True
    assert row["has_closing"] is True
    assert row["sentences_over_40"] == 0
    assert row["paragraphs_over_5_sentences"] == 0
    assert row["headings_count"] >= 1
    assert row["details_separated"] is True
    assert row["readability"] is not None and row["readability"] >= 55
    assert row["pass_R1"] and row["pass_R2"] and row["pass_R3"]
    assert row["pass_R4"] and row["pass_R5"]


def test_wall_of_text_fails_structure_sources():
    row = al.lint_answer(WALL)
    assert row["main_first"] is True          # starts with prose, rambles after
    assert row["has_closing"] is False
    assert row["headings_count"] == 0
    assert row["details_separated"] is False  # code right after the intro
    assert row["sentences_over_40"] >= 1
    assert row["paragraphs_over_5_sentences"] >= 1
    assert row["pass_R1"] is False
    assert row["pass_R2"] is False
    assert row["pass_R3"] is False


def test_mixed_language_and_shown_claims_fail_r5():
    assert al.detect_language(MIXED) == "es"
    count, words = al.lang_mix(MIXED, "es")
    assert count > 0 and "the" in words
    n, phrases = al.shown_claims(MIXED)
    assert n >= 2 and "shown above" in phrases and "see above" in phrases
    row = al.lint_answer(MIXED)
    assert row["lang_mix_count"] > 0
    assert row["shown_claims"] >= 2
    assert row["pass_R5"] is False


def test_score_between_text_counts_only_non_step_messages():
    count, first = al.score_between_text(["STEP 1/3", "Now let me check.", "STEP 2/3"])
    assert count == 1
    assert first == "Now let me check."
    count, first = al.score_between_text(["STEP 1/3", "STEP 2/3"])
    assert count == 0 and first is None


def test_stripping_removes_code_tables_and_urls():
    text = "Hola `code` mundo.\n| a | b |\nhttps://example.com/x\nReal."
    prose = al.strip_for_prose(text)
    assert "code" not in prose and "example.com" not in prose and "| a |" not in prose
    assert "Hola" in prose and "Real." in prose