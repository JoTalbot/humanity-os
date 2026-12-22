"""Read-only GitHub API pagination helpers for the branch audit workflow."""

from urllib.parse import urlencode


def paginated(api, path, get_json, **query):
    """Fetch all pages from a GitHub list endpoint with encoded query parameters."""
    items = []
    page = 1
    while True:
        params = {"per_page": 100, "page": page, **query}
        query_string = urlencode(params)
        batch = get_json(f"{api}/{path}?{query_string}")
        if not isinstance(batch, list):
            raise SystemExit(f"Unexpected API response for {path}; aborting audit.")
        items.extend(batch)
        if len(batch) < 100:
            return items
        page += 1
