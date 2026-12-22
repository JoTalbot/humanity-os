from humanity_os.prune_api import paginated


def test_prune_workflow_paginates_open_prs_with_query_parameters():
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
