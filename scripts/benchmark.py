import argparse
import statistics
import time

import httpx


BASE_URL = "http://127.0.0.1:8000"
WARMUP = 5
REPEATS = 20


def percentile(values, percent):
    values = sorted(values)

    if not values:
        return 0.0

    index = (len(values) - 1) * percent / 100
    lower = int(index)
    upper = min(lower + 1, len(values) - 1)

    if lower == upper:
        return values[lower]

    fraction = index - lower

    return (
        values[lower]
        + (values[upper] - values[lower]) * fraction
    )


def measure(operation):
    for _ in range(WARMUP):
        operation()

    times = []

    for _ in range(REPEATS):
        start = time.perf_counter()

        response = operation()

        elapsed = (
            time.perf_counter() - start
        ) * 1000

        if response.status_code >= 400:
            raise RuntimeError(
                f"HTTP {response.status_code}: "
                f"{response.text}"
            )

        times.append(elapsed)

    return {
        "p50": statistics.median(times),
        "p95": percentile(times, 95),
        "min": min(times),
        "max": max(times),
    }


def print_result(name, result):
    print(
        f"{name:32} "
        f"p50={result['p50']:.3f} ms  "
        f"p95={result['p95']:.3f} ms  "
        f"min={result['min']:.3f} ms  "
        f"max={result['max']:.3f} ms"
    )


def main(profile):
    client = httpx.Client(
        base_url=BASE_URL,
        timeout=30.0,
    )

    login = client.post(
        "/login",
        data={
            "username": "demo",
            "password": "demo",
        },
    )

    if login.status_code != 200:
        raise RuntimeError(
            f"Login failed: {login.text}"
        )

    print(f"profile={profile}")
    print(f"warmup={WARMUP}")
    print(f"repeats={REPEATS}")
    print()

    results = {}

    results["GET /api/services"] = measure(
        lambda: client.get(
            "/api/services"
        )
    )

    results["GET /api/appointments"] = measure(
        lambda: client.get(
            "/api/appointments",
            params={
                "page": 1,
                "size": 20,
            },
        )
    )

    results["GET /api/appointments/1"] = measure(
        lambda: client.get(
            "/api/appointments/1"
        )
    )

    results["GET /api/slots"] = measure(
        lambda: client.get(
            "/api/slots",
            params={
                "service_id": 1,
            },
        )
    )

    results["GET /api/summary"] = measure(
        lambda: client.get(
            "/api/summary"
        )
    )

    print("RESULTS")
    print("-" * 90)

    for name, result in results.items():
        print_result(name, result)

    client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "profile",
        choices=["small", "work"],
    )

    args = parser.parse_args()

    main(args.profile)