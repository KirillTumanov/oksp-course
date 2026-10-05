import httpx


BASE_URL = "http://127.0.0.1:8000"


def main():
    with httpx.Client(base_url=BASE_URL, timeout=30.0) as client:
        login = client.post(
            "/login",
            data={"username": "demo", "password": "demo"},
        )
        if login.status_code != 200:
            raise RuntimeError(f"Login failed: {login.text}")

        paths = [
            "/profile/appointments",
            "/profile/slots",
            "/profile/summary",
        ]
        print("operation | total_ms | db_ms | code_ms | queries")
        print("-" * 80)
        for path in paths:
            response = client.get(path)
            if response.status_code != 200:
                raise RuntimeError(
                    f"{path}: {response.status_code} {response.text}"
                )
            data = response.json()
            print(
                f"{data['operation']} | "
                f"{data['total_ms']:.3f} | "
                f"{data['db_ms']:.3f} | "
                f"{data['code_ms']:.3f} | "
                f"{data['queries']}"
            )


if __name__ == "__main__":
    main()
