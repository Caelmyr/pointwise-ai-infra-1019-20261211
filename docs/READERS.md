# Reader requests

`edge-v1` reads `f64` and `i8`, while `edge-v2` also recognizes `i8x`. Query results include interpreted edition information when requested through the device and handle routes. The preflight route checks a page against a byte budget and reader support. An edition export includes the original hex wire bytes for reconstruction and inspection.
