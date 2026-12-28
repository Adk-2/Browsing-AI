"""Compare actual elapsed batch time against the same local delayed pages."""

import asyncio
import json
from time import perf_counter

from browser.async_reader import AsyncBatchReader, URLPolicy
from tests.local_http_fixture import local_http_fixture


async def benchmark(fixture) -> dict:
    """Use one fresh browser per measurement, identical URLs and reader code."""
    urls = [fixture.url(f"/page-{index}?delay=0.6") for index in range(6)]
    policy = URLPolicy(urls)
    measurements = {}
    for label, concurrency in (("sequential", 1), ("concurrent", 3)):
        fixture.reset()
        reader = AsyncBatchReader(policy, concurrency=concurrency)
        started = perf_counter()
        results = await reader.read_batch(urls)
        elapsed = perf_counter() - started
        if not all(result.success for result in results):
            raise RuntimeError("Local benchmark failed; do not report a speedup")
        if [result.url for result in results] != urls:
            raise RuntimeError("Local benchmark returned unexpected ordering")
        measurements[label] = {
            "concurrency": concurrency,
            "elapsed_seconds": elapsed,
            "peak_http_handlers": fixture.peak_active,
            "successful_pages": len(results),
        }
    measurements["measured_speedup"] = (
        measurements["sequential"]["elapsed_seconds"]
        / measurements["concurrent"]["elapsed_seconds"]
    )
    measurements["fixture"] = {"pages": len(urls), "delay_seconds_per_page": 0.6}
    return measurements


def main() -> None:
    """Keep fixture startup/teardown outside both timed browser lifecycles."""
    with local_http_fixture() as fixture:
        print(json.dumps(asyncio.run(benchmark(fixture)), indent=2))


if __name__ == "__main__":
    main()
