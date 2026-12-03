"""The headless overlay copies the Inkling profile from the preset; keep them in sync."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRESET = ROOT / "plugins/dsh-preset-standard-light/cordis.patch.yml"
OVERLAY = ROOT / "manos/dsh-basalt.overlay.yml"
MSG = ("manos/dsh-basalt.overlay.yml personaSuffix is out of sync with the Inkling profile "
       "in plugins/dsh-preset-standard-light/cordis.patch.yml; re-copy it")


def test_persona_suffix_matches_preset_electron_branch():
    preset_text = PRESET.read_text()
    overlay_text = OVERLAY.read_text()

    m = re.search(r"process\.versions\.electron\s*\?\s*'(INKLING PROFILE[^']*)'", preset_text)
    assert m, "could not find INKLING PROFILE string in the Electron branch of " + str(PRESET)
    preset_profile = m.group(1)

    m2 = re.search(r"personaSuffix:\s*'(INKLING PROFILE[^']*)'", overlay_text)
    assert m2, "could not find personaSuffix starting with INKLING PROFILE in " + str(OVERLAY)
    overlay_profile = m2.group(1)

    assert overlay_profile == preset_profile, MSG
