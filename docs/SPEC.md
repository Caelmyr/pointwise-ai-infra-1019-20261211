# Vector and page formats

A vector microbatch has a logical `width` and nested `batches`. A row declares its key, physical `values`, string mask `valid`, optional layout `offset` and `stride`. Only active logical coordinates contribute. Exactly equal rows with the same key may be received more than once.

Packed pages begin with an eight-byte header and have a stable ASCII document order. Per-row metadata precedes key bytes and a low-bit-first activity mask. An `f64` row stores one binary64 per coordinate. A symmetric `i8` row stores eight scale bytes per block and one signed byte per coordinate, and `i8x` optionally adds two index bytes and eight value bytes per override. Overrides are applied after decoding the quantized blocks. Searches sum products over the query/document mask intersection and exclude hits below the overlap floor.
