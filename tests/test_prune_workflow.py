import ast
import runpy
import textwrap
from pathlib import Path
from urllib.parse import urlencode


def test_prune_workflow_paginates_open_prs_with_query_parameters(tmp_path):
    workflow = Path(".github/workflows/prune-branches.yml").read_text(
        encoding="utf-8"
    )
    script = textwrap.dedent(
        workflow.split("          python - <<'PY'\n", 1)[1].split("\n          PY", 1)[0]
    )
    module = ast.parse(script)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "paginated"
    )
    calls = []
    batches = [[{"number": number} for number in range(1, 101)], [{"number": 101}]]

    def get_json(url):
        calls.append(url)
        return batches[len(calls) - 1]

    namespace = {
        "api": "https://api.github.com/repos/example/project",
        "get_json": get_json,
        "urlencode": urlencode,
    }
    extracted = tmp_path / "pagination_helper.py"
    extracted.write_text(ast.unparse(function), encoding="utf-8")
    namespace = runpy.run_path(str(extracted), init_globals=namespace)
    result = namespace["paginated"]("pulls", state="open")

    assert len(result) == 101
    assert len(calls) == 2
    assert calls[0].endswith("/pulls?per_page=100&page=1&state=open")
    assert calls[1].endswith("/pulls?per_page=100&page=2&state=open")
