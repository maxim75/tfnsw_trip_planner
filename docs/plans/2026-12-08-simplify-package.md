# Plan: simplify the `tfnsw_trip_planner` package

**Status:** draft, awaiting approval. No code has been changed yet.

**Goal:** make the package smaller and easier to read. Behaviour, the public API (including the
`__init__.py` exports) and the conventions in `CLAUDE.md` stay the same.

**Baseline (2026-12-08):** 96 tests pass. The package is 1,502 lines in total.

## Current line counts

| File | Lines | Expected after | Saving |
|---|---:|---:|---:|
| `client.py` | 714 | ~632 | ~82 |
| `models/leg.py` | 83 | ~76 | ~7 |
| `models/location.py` | 83 | ~78 | ~5 |
| `models/stop_event.py` | 76 | ~72 | ~4 |
| `models/stop.py` | 69 | ~66 | ~3 |
| `models/vehicle_position.py` | 67 | 67 | 0 |
| `models/journey.py` | 55 | ~50 | ~5 |
| `models/transport.py` | 45 | ~44 | ~1 |
| `models/service_alert.py` | 44 | ~39 | ~5 |
| `models/enums.py` | 43 | 43 | 0 |
| `__init__.py`, `exceptions.py`, `models/__init__.py` | 38, 38, 35 | unchanged | 0 |
| `models/travel_in_cars.py`, `coordinate.py`, `product.py`, `stop_parent.py`, `hint.py` | 33, 24, 20, 20, 15 | unchanged | 0 |
| **Total** | **1,502** | **~1,387** | **~115 (~8%)** |

The models are already compact, so most of the saving is in `client.py`. Most of that comes
from docstrings and comments, not from logic.

## Changes, biggest and safest first

Risk levels:
- **None:** changes only comments or docstrings.
- **Low:** rewrites logic in a way that gives identical results, and existing tests cover it.
- **Medium:** might change behaviour in an edge case.

### 1. `client.py`: trim docstrings and comments that repeat other docs (about −38 lines, risk: none)

| Where | Change | Saving |
|---|---|---:|
| `TripPlannerClient` class docstring (L117–124) | Drop the endpoint list. Each public method already names its endpoint, and the README and CLAUDE.md list them too. Keep the Parameters and Example sections. | −8 |
| `vehicle_positions` docstring (L646–676) | Shorten to a summary line, one sentence on GPS positions versus timing estimates, the install hint, and short `mode`/`version` entries. Remove the repeated "separate product on the portal" paragraph, which the README already covers. | −12 |
| `find_nearby` docstring, `type_1` entry (L589–597) | Replace the 9-line list of values with "One of `NEARBY_TYPES` (default `"GIS_POINT"`)". The tuple's inline comments (L561–567) remain the single place that documents the values. | −7 |
| `_raise_for_system_errors` docstring (L92–99) | Cut to 2–3 lines: "200 can carry `type: error` messages; only call when the result list is empty." CLAUDE.md already explains why in full. | −6 |
| `VEHICLE_POSITION_V2_MODES` comment (L637–642) | Cut to 3 lines: which feeds were superseded, and why `metro` stays on v1. | −3 |
| `find_stop` inline comment (L271–274) | Merge the two reasons into 2 lines. | −2 |

`help()` output gets shorter. Code is unaffected.

### 2. `client.py`: remove the section banner comments (about −32 lines, risk: none, a matter of taste)

There are 8 banner blocks like `# ---- / # Stop Finder API / # ----` (L169, 239, 311, 462, 512,
555, 618, 699). Each takes 4 lines, including the blank line after it. Most methods map to one
endpoint, so the method names already show the structure. **Skip this step if you like the
banners.** It is the largest saving that is purely cosmetic.

### 3. `models/leg.py`: build the object in one place (about −7 lines, risk: low)

`Leg.from_dict` assigns 7 temporary variables and then passes each one to `cls(...)`. Only
`origin` and `destination` need to be variables, because `is_realtime` uses both. Move
`transport`, `stop_seq`, `raw_coords`/`coords`, `infos`, `hints` and `props` into the `cls(...)`
call directly. The coords comprehension keeps its walrus filter.

### 4. `models/service_alert.py`: shorter timestamp parsing (about −5 lines, risk: low)

```python
modified_str = (data.get("timestamps") or {}).get("lastModification")
try:
    modified = datetime.fromisoformat(modified_str.replace("Z", "+00:00")).astimezone(_SYDNEY_TZ)
except (AttributeError, TypeError, ValueError):
    modified = None
```

This gives the same results as the current code. `None` and integers raise `AttributeError`, and
`""` and other text that is not a date raise `ValueError`, so all of them give `None`.
`test_bad_timestamp` already covers `"not a date"` and `12345`. The line is about 100 characters
long, so `ruff format` may wrap it onto 2 lines. The estimate allows for that.

### 5. `models/journey.py`: conditional expressions (about −5 lines, risk: low)

- `departure_time` becomes `return self.legs[0].origin.departure_time if self.legs else None`. Make the same change to `arrival_time`. Saves 4 lines.
- `summary` becomes a single `return " → ".join(...)`. Saves 1 line.

### 6. `models/location.py`: shorten the fallbacks (about −5 lines, risk: low)

- Shorten the 3-line comment on the name fallback (L38–40) to 1 line. Saves 2 lines.
- `coord=Coordinate.from_list(data.get("coord"))`, and drop `coord_raw`. `from_list` already returns `None` for falsy input. Saves 1 line.
- Parse `STOP_MOT_LIST` without the nested `if`. Saves 1–2 lines:
  ```python
  raw_modes = data.get("modes") or []
  if not raw_modes:
      try:
          mot = str(props.get("STOP_MOT_LIST") or "")
          raw_modes = [int(x) for x in mot.split(",") if x.strip()]
      except ValueError:
          raw_modes = []
  ```
  This gives the same results for a missing value, `None`, `""`, `"1,4,5,9"` and integer values. `test_location.py` covers this.
- Keep the `LocationType` lookup as it is. A shorter form needs either `_value2member_map_.get`, which mypy types as `Enum` and not `LocationType`, or a new enum method. Neither saves anything.

### 7. `client.py`: remove `_get_bytes` (about −4 lines, risk: low)

`_get_bytes` is a one-line private wrapper with a single caller. Write
`self._request(url).content` in `vehicle_positions` instead. No tests refer to it.
`test_vehicle_positions_url.py` stubs the session, not this method.

### 8. `models/stop_event.py`: list comprehension (about −4 lines, risk: low)

- Replace the 6-line loop in `travel_in_cars()` with `return [t for loc in self.onwards_locations if (t := TravelInCars.from_properties(loc.get("properties") or {}))]`. It may wrap to 2–4 lines. `leg.py` already uses this pattern. Instances of `TravelInCars` are always truthy, so the result is the same as `if tic`. Saves about 3 lines.
- `_parse_dt` becomes `return datetime.fromisoformat(...).astimezone(_SYDNEY_TZ)` inside the `try`. Saves 1 line. **The function stays copied in each file**, as CLAUDE.md asks.

### 9. `client.py`: `best_stop` with `next()` (about −3 lines, risk: low)

```python
locations = self.find_stop(query)
return next((loc for loc in locations if loc.is_best), locations[0] if locations else None)
```

The result is identical. `test_best_stop_prefers_is_best` covers it.

### 10. `models/stop.py`: small inlines (about −3 lines, risk: low)

- Inline `wheelchair_access=props.get("WheelchairAccess") == "true"` and drop the `wc` variable. With the old `"false"` default the comparison was also `False`, so the result is unchanged.
- `coord=Coordinate.from_list(data.get("coord"))`, the same change as in step 6.
- Shorten `_parse_dt` the same way as in step 8, keeping it copied in this file.

### 11. `client.py`: small inlines (about −5 lines, risk: low)

- `vehicle_positions`: combine `base` and `feed_path` into one `url`, and filter with `[p for e in feed.entity if (p := VehiclePosition.from_entity(e))]`. Saves 2 lines.
- `get_alerts`: write the one-key `params` dict on a single line. Saves 2 lines.
- `find_nearby`: put `Coordinate(...).to_api_string()` straight into `params` and drop `coord_str`. The order stays longitude first. Saves 1 line.

### 12. `models/transport.py` (about −1 line, risk: low)

`dest` is already `or {}`, so `if dest else ""` does nothing. Write
`destination_name=(data.get("destination") or {}).get("name", "")`.

## Considered and rejected

| Idea | Why not |
|---|---|
| Move `_parse_dt` / `_SYDNEY_TZ` into a shared module | CLAUDE.md says to keep them copied in each model file. |
| A generic `_fetch_list(endpoint, key, Model)` helper for the "get, then map with `from_dict`" pattern | Saves about 1 line overall and adds indirection. `get_alerts` and `find_stop` don't fit it anyway. |
| Share the params between `plan_trip` and `plan_cycling_trip` | About 0 to −3 lines overall once the helper's own signature and call sites are counted. Less obvious than the duplicated dict. |
| A key-case helper in `TravelInCars.from_properties` (`NumberOfCars` / `numberOfCars`) | Saves no lines and is harder to read. |
| Inline `_bool()` | It has 3 callers. `str(v).lower()` is less clear. |
| Let `_to_sydney()` accept `None` to mean now | Saves no lines. `tests/test_client.py:119` calls it directly. |
| Merge the tiny models (`Hint`, `Product`, `StopParent`) | Breaks the one-model-per-file convention. |
| Remove `self.api_key` or the inline comments in `NEARBY_TYPES` | `api_key` is a public attribute. Once step 1 is done, the comments are the only documentation of those values. |

## How to carry it out

- Work on a new branch from `main`. The current checkout is on `chore/stability-and-modernisation`.
- Make one commit per group: client docstrings and banners (steps 1–2), client logic (7, 9, 11), and models (3–6, 8, 10, 12). That way any step can be reverted alone.
- Don't change `pyproject.toml`, `__init__.py` or `models/__init__.py`. Leave the version bump to whoever cuts the release.

## Verification

Run these after each commit:

```bash
.venv/bin/python -m pytest tests/ -v          # all 96 tests must pass
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy tfnsw_trip_planner
```

Check that the public API is unchanged. The output must match before and after:

```bash
.venv/bin/python -c "import tfnsw_trip_planner as t, tfnsw_trip_planner.models as m; print(sorted(t.__all__), sorted(m.__all__))"
git diff main --stat -- tfnsw_trip_planner/__init__.py tfnsw_trip_planner/models/__init__.py   # expect no output
```

Then compare the line counts with the table above:

```bash
wc -l tfnsw_trip_planner/*.py tfnsw_trip_planner/models/*.py
```
