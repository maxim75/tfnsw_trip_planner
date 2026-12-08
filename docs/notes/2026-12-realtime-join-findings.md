# Real-time join findings (spike, 2026-12-09)

Recorded live against the TfNSW API on 2026-12-09 with `scripts/spike_realtime_join.py`.
Stops used: bus `200812` (Railway Square, Sydney) with `--mode buses`; train `200060` (Central
Station) with `--mode sydneytrains`; light rail `204089` (Lilyfield) with
`--mode lightrail/innerwest`. Trip calls: `200812 -> 202210` (bus) and `200060 -> 200070` (train).

**Join result: the direct join works for all three modes** (no fallback needed). A stop event's
`RealtimeTripId` equals the GTFS-RT vehicle `trip_id` (`VehiclePosition.trip_id`) for buses,
Sydney Trains and light rail. Unmatched events were services not currently in that feed (e.g. a
bus not yet started, Metro/regional trains and the L2 light rail, which live in other feeds).

## (a) Real-time trip ID JSON path

- Stop event (`departure_mon`): `stopEvents[].properties.RealtimeTripId`
  (identical value in `stopEvents[].properties.AVMSTripID`). Example (bus 422): `"2618621"`;
  train T1: `"142D.959.153.16.A.8.92909447"`; light rail L1: `"48886-1023"`.
- Trip leg (`trip`): `journeys[].legs[].transportation.properties.RealtimeTripId`
  (also `...properties.AVMSTripID`). Example (bus leg, in `tests/fixtures/trip_sample.json`): `"2037329"`; train example from a separate run (T4 leg): `"602A.959.153.16.T.8.92903128"`.
  Walking legs have no `transportation`.
- Not the join key: `transportation.properties.tripCode` (small int, e.g. `124`) and
  `transportation.properties.gtfsTripId` (e.g. `"3001.nsw-2-T1-W.1.TA.5285.sj2"`). Neither equals
  a vehicle `trip_id` nor a schedule `trips.txt` `trip_id`.
- Nullability: `RealtimeTripId` is absent on some events (unmonitored services; `realtimeStatus`
  empty in 25 of 120 events recorded). Treat as optional.

## (b) Equals GTFS-RT `trip.trip_id`?

Yes. Matches observed: bus `2618621` -> vehicle `43054_219824453_2459_422`; train
`142D.959.153.16.A.8.92909447` -> vehicle `1843.9079.1938.4361.1924.5170.9314.2092`; light rail
`48886-1023` -> vehicle `830694`. It also equals `trips.txt` `trip_id` in the matching schedule
zip (bus 37/40 events, train 18/40, light rail 30/40 hit; misses are other operators' zips).

## (c) `Transport.id` -> GTFS `route_id` rule

`Transport.id` (e.g. `nsw:74422: :H:sj2`) cannot be mapped to a `route_id` by string rule alone:

- Preferred, exact: look up `RealtimeTripId` in the schedule `trips.txt` (`trip_id` column) to get
  `route_id` and `shape_id` (e.g. `2618621` -> `route_id=2459_422`, `shape_id=229430`; train
  `142D...` -> `WST_1a`; light rail `48886-1023` -> `IWLR-191`, `shape_id=L10008`).
  Or take `route_id` straight from the matched vehicle.
- Fallback (no trip hit): `route_id` rows in `routes.txt` where `route_short_name ==
  transportation.number` (for trains `number` is the line, e.g. `T4`), additionally requiring
  `agency_id == transportation.operator.id` for buses and light rail (`2459`, `LR`). For trains
  one line has many routes (`ESI_1a..2f`, `WST_1a..2d`: one per stopping pattern), so a line
  match is ambiguous; filter by direction (`:H:`/`:R:` in `Transport.id` is not a reliable
  `direction_id`) or fall back to the vehicle/trips lookup.
- Vehicle-feed `route_id` formats (differ by mode):
  - buses: `<operator.id>_<number>`, e.g. `2459_422` (equals `routes.txt` `route_id`);
  - Sydney Trains: `<line code>_<pattern>`, e.g. `WST_1a`, `ESI_2a`, `NTH_2a`; the prefix is not
    `number` (`T1`) so the README's `<prefix>_<routeShortName>` does NOT hold for trains;
  - light rail (innerwest): `IWLR-191` (no short name in the id; `routes.txt` short name is `L1`).

## (d) GTFS schedule URL per mode and size

Base: `https://api.transport.nsw.gov.au/v1/gtfs/schedule/<path>`, same `Authorization: apikey`
header. HEAD returns 200 `application/zip` but **no `Content-Length`** (gzip transfer, header
absent); size is only known by downloading. Measured download sizes:

| Path | Status | Downloaded bytes |
|---|---|---|
| `lightrail/innerwest` | 200 | 423,812 |
| `buses/SBSC006` (one operator) | 200 | 6,383,467 |
| `sydneytrains` | 200 | 14,079,522 |
| `buses` (all operators) | 200 | not downloaded (HEAD only; expect large) |
| `buses/ReplacementBus`, `metro`, `ferries/sydneyferries` | 200 | not downloaded (HEAD only) |

`schedule/complete` is 404. Zips contain `routes.txt, trips.txt, stops.txt, stop_times.txt,
shapes.txt, calendar*.txt, agency.txt` (`shapes.txt` is present in all
three zips). `trips.txt` columns include `route_id, trip_id, shape_id, direction_id`.

## (e) Cancellation and occupancy JSON paths

- Cancellation (stop event): `stopEvents[].isCancelled` (`true`; key absent otherwise) and
  `stopEvents[].realtimeStatus` contains `"TRIP_CANCELLED"` (observed:
  `["TRIP_CANCELLED","MONITORED"]` with `isCancelled: true` on bus 501; one train event had
  `isCancelled: true` with `["MONITORED"]` only, so use `isCancelled` as the primary signal).
  Other `realtimeStatus` values seen: `MONITORED`, `EXTRA_TRIP`, or missing/empty.
- Cancellation (trip leg): no cancelled leg was observed; the leg exposes
  `journeys[].legs[].realtimeStatus` (list, e.g. `["MONITORED"]`) and
  `isRealtimeControlled`; `isCancelled` on a leg is unconfirmed, read it null-tolerantly.
- Occupancy (stop event): `stopEvents[].location.properties.occupancy`, values seen
  `MANY_SEATS`, `FEW_SEATS`, `STANDING_ONLY`; absent when unknown.
- Occupancy (trip leg): per stop, `journeys[].legs[].stopSequence[].properties.occupancy`
  (same values; `null`/absent on walking legs and some stops). There is no leg-level field.

## (f) Alert keys (`add_info`, `infos.current[]`)

- id: `id` (e.g. `"ea0431494348af0c6b85e77c2557ffd10e3655f7"`, `"ems-73529"`); also `version`.
- priority: `priority`, values seen `veryLow`, `low`, `normal` (also `high` expected).
- type: `type`, values seen `tripMessage`, `lineInfo`, `stopInfo`, `infrastructure`;
  `properties.announcementType` (e.g. `serviceChange`) is a secondary classification.
- validity periods: `timestamps.validity[]` of `{from, to, isOpenEnd}` (ISO UTC, e.g.
  `"2025-05-14T07:27:00Z"`, open end `"2500-12-31T00:00:00Z"`); also `timestamps.availability`
  `{from, to, isOpenEnd}`, `timestamps.creation`, `timestamps.lastModification`,
  `timestamps.expiration`.
- Other keys on an alert: `affected` (`lines`, `stops`), `infoLinks[]`, `properties`,
  `subtitle`, `content`, `url`, `urlText`. `properties` is now exposed as
  `ServiceAlert.properties`; `tests/fixtures/add_info_sample.json` has `AlertCause`: `unknown`
  and `announcementType`: `serviceChange`. Stop events also carry `infos[]` with the same shape
  (`timestamps.creation`, `priority`, `id`, `version`, `type`, `properties`).
- `infos.affected` at the top level is a very large aggregate (1588 lines, 165 stops); the
  fixture trims it to 2 entries each.

## Fixtures

`tests/fixtures/departure_mon_sample.json` (3 bus stop events: normal with occupancy and
`infos`, FEW_SEATS, cancelled), `trip_sample.json` (1 journey with a single bus leg, RealtimeTripId `2037329`) and
`add_info_sample.json` (3 alerts, `infos.affected` trimmed) are untouched API responses except
for those trims. They were grepped for the API key: clean.
