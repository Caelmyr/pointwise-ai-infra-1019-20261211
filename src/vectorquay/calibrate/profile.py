import math
import statistics
from time import perf_counter_ns
import tracemalloc


def bench_steps(operations, repetitions, size):
    times = {key: [] for key in operations}
    results = {}
    tracemalloc.start()
    try:
        for _ in range(repetitions):
            for name, operation in operations.items():
                begin = perf_counter_ns()
                results[name] = operation(results)
                times[name].append(perf_counter_ns() - begin)
        memory = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    latency = {}
    for phase, observations in times.items():
        ordered = sorted(observations)
        latency[phase] = {
            'p50_ms': statistics.median(ordered) / 1e6,
            'p95_ms': ordered[math.ceil(0.95 * repetitions) - 1] / 1e6,
            'per_second': size * repetitions * 1e9 / max(1, sum(ordered)),
        }
    return {'peak_bytes': memory, 'measured': latency, 'size': size, 'passes': repetitions}, results
