# SPDX-License-Identifier: GPL-3.0-or-later
"""Verwerking van RWS DCSM-FM 100 m (NOOS-Matroos) tot gebiedspakketten voor AvNav."""
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def laad_gebied(gid: str) -> dict:
    with open(os.path.join(ROOT, "regions", f"{gid}.json")) as f:
        return json.load(f)


def alle_gebieden() -> list:
    return sorted(n[:-5] for n in os.listdir(os.path.join(ROOT, "regions")) if n.endswith(".json"))
