"""Versioned fixture counts; retain historical observations when coverage grows.

These are complete extractor totals for the old isolated fixture copies, not
independent recall denominators. See study report 11 for source-level evidence.
"""

HISTORICAL_0_20_41 = {
    'renpy-butterfly-soup': 5202, 'renpy-old-digital': 323, 'renpy8-charlies-trial': 344,
    'rpgvx-witchhouse': 967, 'tyrano-sky-above': 182, 'rpgmz-nothing': 0,
    'tyrano-christmas-eve': 0, 'godot-pong': 0, 'unity-il2cpp-untrust-us': 0, 'unity-mono-karlson': 0,
    'nscripter-maysky': 0,
    'renpy-old-digital-outer': 443,
}
CURRENT_0_20_42 = {
    'renpy-butterfly-soup': 5204, 'renpy-old-digital': 488, 'renpy8-charlies-trial': 362,
    'rpgvx-witchhouse': 1103, 'tyrano-sky-above': 185, 'rpgmz-nothing': 38,
    'tyrano-christmas-eve': 91, 'godot-pong': 3, 'unity-il2cpp-untrust-us': 58, 'unity-mono-karlson': 51,
    'nscripter-maysky': 3328,
    'renpy-old-digital-outer': 608,
}


def current_count(sample, historical):
    if HISTORICAL_0_20_41[sample] != historical:
        raise ValueError(f'{sample}: historical fixture observation changed')
    return CURRENT_0_20_42[sample]
