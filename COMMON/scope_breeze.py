"""Conservative static folder-scope evidence from Airflow's Breeze pytest runner."""

import ast
import re


BREEZE_RUN_TESTS = "dev/breeze/src/airflow_breeze/utils/run_tests.py"


def _root_name(node):
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _writes(node, name):
    return isinstance(getattr(node, "ctx", None), (ast.Store, ast.Del)) and _root_name(node) == name


def _method_call(node, name):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and _root_name(node.func.value) == name)


def _assigned_value(module, name):
    assignments = []
    for node in module.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            assignments.append((node.target, node.value))
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id == name:
                assignments.append((node.targets[0], node.value))
    if len(assignments) != 1:
        return None
    target, value = assignments[0]
    # Direct reassignment, subscript writes or mutation calls make the mapping
    # uncertain. This is not a general alias/data-flow interpreter.
    for node in ast.walk(module):
        if node is not target and _writes(node, name):
            return None
        if _method_call(node, name) and node.func.attr not in {"get", "copy", "keys", "values", "items"}:
            return None
    return value


def _provider_folder_removal(function, call):
    """Recognize only Breeze's existing provider-folder argument-removal loops."""
    if (call.func.attr != "remove" or len(call.args) != 1 or call.keywords
            or not isinstance(call.args[0], ast.Name)):
        return False
    folder = call.args[0].id
    helper = {"suspended_test_folder": "get_suspended_test_provider_folders()",
              "excluded_test_folder": "get_excluded_test_provider_folders(python_version)"}.get(folder)
    if helper is None:
        return False
    collection = folder + "s"
    # Bind the exception to the actual directory-list assignment and loop, not
    # merely a local variable with a suggestive name.
    nodes = list(ast.walk(function))
    target = ast.parse(f"{collection} = {helper}").body[0]
    assignments = [node for node in function.body if ast.dump(node) == ast.dump(target)]
    if len(assignments) != 1 or any(
        (_writes(node, collection) and node is not assignments[0].targets[0])
        or _method_call(node, collection) for node in nodes
    ):
        return False
    loops = [node for node in nodes if isinstance(node, ast.For)
             and isinstance(node.target, ast.Name) and node.target.id == folder
             and isinstance(node.iter, ast.Name) and node.iter.id == collection
             and call in ast.walk(node)]
    return len(loops) == 1 and not any(
        _writes(node, folder) and node is not loops[0].target for node in nodes
    )


def _args_preserved(function, guard):
    """Reject obvious resetting or destructive editing of args after a guard."""
    for node in ast.walk(function):
        if getattr(node, "lineno", 0) <= guard.end_lineno:
            continue
        if _writes(node, "args"):
            return False
        if _method_call(node, "args") and node.func.attr not in {"append", "extend"}:
            if not _provider_folder_removal(function, node):
                return False
    return True


def _same_shape(node, expression):
    return ast.dump(node) == ast.dump(ast.parse(expression, mode="eval").body)


def _literal_roots(value, pattern):
    if not isinstance(value, (ast.List, ast.Tuple)):
        return None
    roots = []
    for entry in value.elts:
        if not isinstance(entry, ast.Constant) or not isinstance(entry.value, str):
            return None
        root = entry.value.rstrip("/")
        if not re.fullmatch(pattern, root):
            return None
        roots.append(root)
    return set(roots) or None


def _provider_patterns(node):
    """Recognize only Breeze's literal root-relative glob comprehensions/concatenation."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _provider_patterns(node.left), _provider_patterns(node.right)
        return left | right if left and right else None
    if not isinstance(node, ast.ListComp) or len(node.generators) != 1:
        return None
    iterator = node.generators[0].iter
    if not isinstance(iterator, ast.Call) or len(iterator.args) != 1:
        return None
    pattern = iterator.args[0]
    if not isinstance(pattern, ast.Constant) or not isinstance(pattern.value, str):
        return None
    if not re.fullmatch(r"providers/\*(?:/\*)?/tests/integration/?", pattern.value):
        return None
    expected = ("[path.relative_to(AIRFLOW_ROOT_PATH).as_posix() "
                f"for path in AIRFLOW_ROOT_PATH.glob({pattern.value!r})]")
    return {pattern.value.rstrip("/")} if _same_shape(node, expected) else None


def _provider_roots(module, value, dirs):
    literal = _literal_roots(value, r"providers/[\w.-]+(?:/[\w.-]+)?/tests/integration")
    if literal is not None:
        return literal & dirs
    if not isinstance(value, ast.Name):
        return None
    if any(_writes(node, "AIRFLOW_ROOT_PATH") for node in ast.walk(module)):
        return None
    assigned = _assigned_value(module, value.id)
    if not isinstance(assigned, ast.Call) or len(assigned.args) != 1 or assigned.keywords:
        return None
    if not isinstance(assigned.func, ast.Name) or assigned.func.id != "sorted":
        return None
    patterns = _provider_patterns(assigned.args[0])
    if patterns is None:
        return None
    # Path.glob's * matches one path segment. Expand against the pinned tree,
    # not the current checkout or fnmatch's slash-crossing wildcard semantics.
    return {
        folder for folder in dirs
        if any(re.fullmatch(re.escape(pattern).replace(r"\*", r"[\w.-]+"), folder)
               for pattern in patterns)
    }


def inspect_breeze_scope(configs: dict[str, str], dirs: set[str]) -> tuple[dict[str, dict], list[str]]:
    """Extract explicit non-integration pytest ignores without importing Breeze.

    This recognises the integration groups' literal folder mapping and exact
    top-level guard/loop idiom from generate_args_for_pytest. Other groups,
    dynamic selectors, non-test roots and unsupported variants are not inferred.
    """
    source = BREEZE_RUN_TESTS
    if source not in configs:
        return {}, []
    notes, rules = [], {}
    try:
        module = ast.parse(configs[source])
        mapping = _assigned_value(module, "TEST_GROUP_TO_TEST_FOLDERS")
        functions = [node for node in module.body if isinstance(node, ast.FunctionDef)
                     and node.name == "generate_args_for_pytest"]
        if (not isinstance(mapping, ast.Dict) or len(functions) != 1
                or any(_writes(node, "GroupOfTests") for node in ast.walk(module))
                or not all(isinstance(key, ast.Attribute) and isinstance(key.value, ast.Name)
                           and key.value.id == "GroupOfTests" for key in mapping.keys)):
            raise ValueError("unsupported test-group mapping or pytest runner")
        group_names = [key.attr for key in mapping.keys]
        if len(group_names) != len(set(group_names)) or not {"CORE", "PROVIDERS"} <= set(group_names):
            raise ValueError("ambiguous or missing ordinary test groups")
        groups = dict(zip(group_names, mapping.values))
        function = functions[0]
        if not any(arg.arg == "test_group" for arg in function.args.args + function.args.kwonlyargs):
            raise ValueError("missing test-group argument")
        if not function.body or not isinstance(function.body[-1], ast.Return) or not isinstance(
            function.body[-1].value, ast.Name
        ) or function.body[-1].value.id != "args":
            raise ValueError("unsupported pytest argument return")
        if any(isinstance(node, ast.Return) and node is not function.body[-1]
               or _writes(node, "test_group") for node in ast.walk(function)):
            raise ValueError("early return or changed test group")

        for group in ("INTEGRATION_CORE", "INTEGRATION_PROVIDERS"):
            expected_guard = ast.parse(
                f"if test_group != GroupOfTests.{group}:\n"
                f"    for group_folder in TEST_GROUP_TO_TEST_FOLDERS[GroupOfTests.{group}]:\n"
                '        args.append(f"--ignore-glob={group_folder}/*")\n'
            ).body[0]
            guards = [node for node in function.body
                      if ast.dump(node) == ast.dump(expected_guard)]
            value = groups.get(group)
            roots = (_literal_roots(value, r"airflow-core/tests/integration")
                     if group == "INTEGRATION_CORE" else _provider_roots(module, value, dirs))
            if len(guards) != 1 or roots is None or not _args_preserved(function, guards[0]):
                notes.append(f"{source}: unsupported Breeze {group} exclusion; retained uncertain paths.")
                continue
            for root in sorted(roots & dirs):
                rules[root] = {
                    "source": f"{source}:{guards[0].lineno}-{guards[0].end_lineno}",
                    "reason": f"Breeze {group}: ordinary/non-integration test groups explicitly add pytest --ignore-glob",
                }
    except (SyntaxError, ValueError, TypeError, RecursionError):
        notes.append(f"{source}: unsupported Breeze test-group configuration; retained uncertain paths.")
    return rules, notes
