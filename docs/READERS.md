# Reader requests

`edge-v1` reads `f64` and `i8`, while `edge-v2` also recognizes `i8x`. Query results include interpreted edition information when requested through the device and handle routes. The preflight route checks a page against a byte budget and reader support. An edition export includes the original hex wire bytes for reconstruction and inspection.

## Delivery and residency

`POST /deliver` places an already published edition into a device family's
resident cache. The body selects `family`, `client`, optional `revision`
(defaults to the latest edition) and `budget` (defaults to 112 bytes). Delivery
is refused when the client protocol cannot decode the encoding or when adding
the page would exceed the family's resident budget; repeated delivery of the
same revision is idempotent and never charges twice. Only resident entries
count against the new-shift cache, so historical pages kept on disk for older
tablets consume no residency.

The read path resolves a device target in two steps: a registered resident
revision wins, otherwise the newest historically published revision the
protocol can decode is served through the disk index. `GET /resident` reports
`used_bytes`, `budget_bytes`, `remaining_bytes`, the resident entries and one
record per published revision tagged `resident`, `retained` (queryable through
the disk path but not resident) or `disk-only` (never resident), including a
per-protocol `client_views` matrix.

Two rollouts are therefore expressible: deliver the compact calibrated page
resident to `edge-v2` while `edge-v1` keeps its legacy disk page, or publish a
compatible high-precision page (for example `f64`) that every device queries
through the disk path without any resident entry.

## Reader handles

Leases pin the concrete revision they were issued against, including its
checksum and version number. A `/read` always evaluates that pinned revision,
even after newer editions are published and the service has been restarted;
closed handles stop resolving. Newly issued handles follow the device read
path above and therefore receive the revision their protocol is meant to read.
The read and device-query responses expose the version document, the source
(`resident` or `disk`) and the residency occupancy so callers can re-verify the
exact hit and revision.
