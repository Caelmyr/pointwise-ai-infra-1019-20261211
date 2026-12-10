# Index pipeline

The sample reader normalizes strided positions and groups requests by document key. The codec builds a physical page and restores decoded rows. Search uses only decoded rows and their active masks. The calibration tool compares independent candidates to a full-precision page and emits ranks, error measures, bytes and resource use. The catalog stores original packed bytes, content digests and monotonically numbered versions. The reader library registers client protocols and issues SQLite-backed reader handles, while the bridge exposes local and HTTP calls.
