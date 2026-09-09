# Timeline fixtures (P1-7)

Three real timelines, saved **before** any parser exists — so the fixtures
constrain the parser rather than the parser defining its own test.

These are the only raw timelines kept anywhere. P2-3 forbids persisting timeline
blobs in the database (1–3 MB each); these files are the deliberate exception.

## Required coverage

- [ ] one `LOW` game (Gold/Platinum)
- [ ] one `MID` game (Emerald/Diamond)
- [ ] one `HIGH` game (Master+)
- [ ] **at least one where an outer turret falls well before 14:00** — this is
      what the `laning_end_s` parser (§6.0) is tested against. A fixture set
      where every lane runs the full 14 minutes cannot exercise it at all.
- [ ] preferably one containing an `ITEM_UNDO` — P2-3 must resolve those at
      parse time
- [ ] preferably one remake or early surrender (edge case)

Name them `<band>_<matchid>.json`.
