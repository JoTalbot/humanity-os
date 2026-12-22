from humanity_os.prune_api import paginated


def test_paginated_open_prs_reads_all_pages_and_encodes_query():
    calls = []
    batches = [
        [{"number": number} for number in range(1, 101)],
        [{"number": 101}],
    ]

    def get_json(url):
        calls.append(url)
        return batches[len(calls) - 1]

    result = paginated(
        "https://api.github.com/repos/example/project",
        "pulls",
        get_json,
        state="open",
    )

    assert len(result) == 101
    assert len(calls) == 2
    assert calls[0].endswith("/pulls?per_page=100&page=1&state=open")
    assert calls[1].endswith("/pulls?per_page=100&page=2&state=open")


def test_paginated_fails_closed_on_non_list_response():
    def get_json(_url):
        return {"message": "rate limited"}

    try:
        paginated("https://api.github.com/repos/example/project", "pulls", get_json)
    except SystemExit as exc:
        assert "Unexpected API response" in str(exc)
    else:
        raise AssertionError("non-list API response must abort the audit")
