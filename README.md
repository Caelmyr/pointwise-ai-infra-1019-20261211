# Vectorquay

Vectorquay compares packed representations of roadside image embeddings and keeps versioned index pages for edge readers.

## Run locally with Python 3.11

```bash
export PYTHONPATH=src
python3 -m unittest discover -s tests -v
python3 -m vectorquay --store /tmp/quay-demo.db demo
python3 -m vectorquay bench --rows 1400 --trials 5
python3 -m vectorquay fuzz --rows 113 --trials 13
```

## Try the road image comparison

```bash
python3 -m vectorquay --store /tmp/quay-road.db call POST /candidates fixtures/outlier.json
python3 -m vectorquay --store /tmp/quay-road.db call POST /publish fixtures/full-page.json
python3 -m vectorquay --store /tmp/quay-road.db call POST /for-device fixtures/reader-query.json
python3 -m vectorquay --store /tmp/quay-road.db call GET '/resident?family=roadside&budget=112'
```

Use `call` for one local route invocation or `serve` for the same HTTP control surface. The packed-page layout and route groups are documented in `docs/`.

## Calibrated page delivery and reader handles

`POST /deliver` admits a published revision into a device family's resident
cache (the shift budget defaults to 112 bytes). Handles issued through
`POST /lease` pin the revision they were issued, so `POST /read` replays the
same hit and version after restarts and later publications; `GET /resident`
distinguishes resident, retained and disk-only pages per protocol.

```bash
python3 -m vectorquay --store /tmp/quay-road.db call POST /deliver < deliver.json
# {"family":"roadside","client":"edge-v2","budget":112}
```

The complete outlier/masked-outlier replay — per-row, batched, reversed and
padded-stride layouts, the 112-byte v1/v2 delivery and the cross-restart
handle check — runs as:

```bash
PYTHONPATH=src python3 -I scripts/acceptance.py
```

## Optional container

```bash
docker compose up --build
```
