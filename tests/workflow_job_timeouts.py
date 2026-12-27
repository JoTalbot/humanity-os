"""Safe YAML parsing shared by CI and Release workflow timeout guards."""

import yaml


class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate and unhashable mapping keys."""


def _construct_unique_mapping(
    loader: _UniqueKeyLoader,
    node: yaml.nodes.MappingNode,
    deep: bool = False,
) -> dict[object, object]:
    explicit_keys: set[object] = set()
    for key_node, _ in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in explicit_keys
            explicit_keys.add(key)
        except TypeError as error:
            raise yaml.constructor.ConstructorError(
                None,
                None,
                f"unhashable mapping key {key!r}",
                key_node.start_mark,
            ) from error
        if duplicate:
            raise yaml.constructor.ConstructorError(
                None,
                None,
                f"duplicate mapping key {key!r}",
                key_node.start_mark,
            )

    # Keep SafeLoader's YAML anchor / merge semantics while rejecting duplicate
    # explicit keys. An explicit value may intentionally override an inherited key.
    loader.flatten_mapping(node)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def workflow_job_timeouts(workflow: str, workflow_name: str) -> dict[str, int]:
    """Return all job-level timeouts, failing closed on invalid YAML or structure."""
    try:
        document = yaml.load(workflow, Loader=_UniqueKeyLoader)
    except yaml.constructor.ConstructorError as error:
        if "duplicate mapping key" in str(error):
            raise AssertionError(
                f"{workflow_name} workflow must not contain duplicate mapping keys"
            ) from error
        if "unhashable mapping key" in str(error):
            raise AssertionError(
                f"{workflow_name} workflow must not contain unhashable mapping keys"
            ) from error
        raise AssertionError(f"{workflow_name} workflow must be valid YAML") from error
    except yaml.YAMLError as error:
        raise AssertionError(f"{workflow_name} workflow must be valid YAML") from error

    assert isinstance(document, dict), f"{workflow_name} workflow must be a YAML mapping"
    jobs = document.get("jobs")
    assert isinstance(jobs, dict) and jobs, (
        f"{workflow_name} workflow must define at least one job"
    )

    timeouts: dict[str, int] = {}
    for job_name, job in jobs.items():
        assert isinstance(job_name, str) and job_name, (
            f"{workflow_name} job identifiers must be non-empty strings; "
            f"got {job_name!r}"
        )
        assert isinstance(job, dict), f"{workflow_name} job {job_name!r} must be a mapping"
        timeout = job.get("timeout-minutes")
        assert isinstance(timeout, int) and not isinstance(timeout, bool), (
            f"{workflow_name} job {job_name!r} must define an integer job-level timeout"
        )
        timeouts[job_name] = timeout
    return timeouts
