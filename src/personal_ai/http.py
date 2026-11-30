"""Cliente JSON pequeno, sem dependencia de SDK remoto."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class LocalAPIError(RuntimeError):
    pass


def json_request(url: str, *, payload: dict | None = None,
                 key: str | None = None, timeout: int = 10,
                 extra_headers: dict[str, str] | None = None) -> dict:
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if extra_headers:
        headers.update(extra_headers)
    request = Request(url, data=json.dumps(payload).encode("utf-8") if payload is not None else None,
                      headers=headers, method="POST" if payload is not None else "GET")
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        raise LocalAPIError(f"Falha ao acessar {url}: {exc}") from exc
