import re
import xml.etree.ElementTree as ET
from pathlib import Path

ORDNER = Path(__file__).parent.parent


def felder():
    return {c.get("Target"): c for c in ET.parse(ORDNER / "unraid/ablesung.xml").getroot().iter("Config")}


def test_vorlage_passt_zum_programm():
    bekannt = set(re.findall(r'umgebung\.get\("(\w+)"', (ORDNER / "app/main.py").read_text("utf-8")))
    variablen = {k for k, c in felder().items() if c.get("Type") == "Variable"}
    assert variablen == bekannt - {"DATA_DIR"}
    assert (felder()["8080"].text, felder()["/data"].text) == ("8086", "/mnt/user/appdata/ablesung")


def test_vorlage_verdeckt_zugangsdaten_und_enthaelt_keine():
    for name in ("APP_PASSWORT", "HA_TOKEN", "CLAUDE_TOKEN", "MAIL_PASSWORT"):
        assert felder()[name].get("Mask") == "true", name
    for c in felder().values():
        if c.get("Type") == "Variable":
            assert not c.text and not c.get("Default")


def test_image_enthaelt_nur_das_programm():
    zeilen = (ORDNER / ".dockerignore").read_text("utf-8").split()
    assert zeilen[0] == "*" and {z for z in zeilen if z[0] == "!"} == {"!app", "!pyproject.toml", "!uv.lock"}
