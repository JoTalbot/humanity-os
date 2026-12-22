import ast
from pathlib import Path


def test_prune_workflow_paginates_open_prs_with_query_parameters():
    workflow = Path(".github/workflows/prune-branches.yml").read_text()
    script = workflow.split("          python - <<'PY'\n", 1)[1].split("\n          PY", 1)[0]
    module = ast.parse(script)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "paginated"
    )
    calls = []
    batches = [[{"number": number} for number in range(1, 101)],
               [{"number": 101}]]

    def get_json(url):
        calls.append(url)
        return batches[len(calls) - 1]

    namespace = {"api": "https://api.github.com/repos/example/project",
                 "get_json": get_json}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "<workflow>", "exec"),
         namespace)
    result = namespace["paginated"]("pulls", state="open")

    assert len(result) == 101
    assert len(calls) == 2
    assert calls[0].endswith("/pulls?per_page=100&page=1&state=open")
    assert calls[1].endswith("/pulls?per_page=100&page=2&state=open")
