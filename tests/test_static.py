import re

from app.main import STATIC


def test_keine_fremden_adressen():
    dateien = [p for p in STATIC.iterdir() if p.suffix in (".html", ".js", ".css", ".webmanifest")]
    assert {"index.html", "app.js", "style.css", "manifest.webmanifest"} <= {p.name for p in dateien}
    for p in dateien:
        assert not re.search(r"(https?:)?//[a-z]", p.read_text("utf-8").replace("// ", "")), p.name


def test_kein_ungeschuetztes_html():
    """Alle Texte werden über textContent eingesetzt, nie als HTML."""
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", (STATIC / "app.js").read_text("utf-8"))


def test_eingebundene_dateien_gibt_es():
    html = (STATIC / "index.html").read_text("utf-8")
    for name in re.findall(r'(?:src|href)="/static/([^"]+)"', html):
        assert (STATIC / name).exists(), name


def test_keine_stile_im_skript():
    """Die Sicherheitsregeln der Seite blockieren style-Attribute."""
    assert not re.search(r'\bstyle\s*=|\bstyle:\s*"(?!currency|percent)', (STATIC / "app.js").read_text("utf-8"))
    assert "style=" not in (STATIC / "index.html").read_text("utf-8")
