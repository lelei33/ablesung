import re

from app.main import STATIC


def test_keine_fremden_adressen():
    dateien = [p for p in STATIC.iterdir() if p.suffix in (".html", ".js", ".css", ".webmanifest")]
    assert {"index.html", "app.js", "style.css", "manifest.webmanifest"} <= {p.name for p in dateien}
    for p in dateien:
        text = p.read_text("utf-8").replace("// ", "").replace("http://www.w3.org/2000/svg", "")   # Formatname, wird nie geladen
        assert not re.search(r"(https?:)?//[a-z]", text), p.name


def test_kein_ungeschuetztes_html():
    """Alle Texte werden über textContent eingesetzt, nie als HTML."""
    for datei in STATIC.glob("*.js"):
        assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", datei.read_text("utf-8")), datei


def test_eingebundene_dateien_gibt_es():
    html = (STATIC / "index.html").read_text("utf-8")
    for name in re.findall(r'(?:src|href)="/static/([^"]+)"', html):
        assert (STATIC / name).exists(), name


def test_keine_stile_im_skript():
    """Die Sicherheitsregeln der Seite blockieren style-Attribute."""
    for datei in STATIC.glob("*.js"):
        assert not re.search(r'\bstyle\s*=|\bstyle:\s*"(?!currency|percent)', datei.read_text("utf-8")), datei
    assert "style=" not in (STATIC / "index.html").read_text("utf-8")


def test_freiwillige_felder_sind_gekennzeichnet():
    assert '"freiwillig"' in (STATIC / "app.js").read_text("utf-8")
