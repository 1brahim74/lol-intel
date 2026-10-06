"""Regenerate src/lol_intel/counters/roster.py from web/src/data/champions.json."""

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
ids = sorted(int(k) for k in json.loads((ROOT / "web/src/data/champions.json").read_text(encoding="utf-8"))["champions"])
body = ",\n    ".join(", ".join(str(i) for i in ids[n:n + 10]) for n in range(0, len(ids), 10))
source = (ROOT / "src/lol_intel/counters/roster.py").read_text(encoding="utf-8")
head = source[: source.index("CHAMPION_IDS")]
(ROOT / "src/lol_intel/counters/roster.py").write_text(
    head + "CHAMPION_IDS: frozenset[int] = frozenset(\n    {\n    " + body + ",\n    }\n)\n",
    encoding="utf-8",
    newline="\n",
)
print(len(ids), "champion ids written")
