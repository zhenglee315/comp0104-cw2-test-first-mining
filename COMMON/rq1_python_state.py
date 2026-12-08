"""Recognise a checked dictionary mutation observed through a JSON decoder."""

import ast
from dataclasses import dataclass
from functools import lru_cache

from .rq1_python import _bound_names, dotted, module_symbol_head, qualified, resolve_symbol, static_imports


@dataclass(frozen=True)
class StateCheck:
    writer: tuple[str, str]
    decoder: tuple[str, str]
    model: tuple[str, str]
    argument: int
    field: str
    group: str
    key: str
    call_line: int
    payload_keys: dict[int, frozenset[str]]


def _literal(node, kind):
    return node.value if isinstance(node, ast.Constant) and type(node.value) is kind else None


def _name(node, name):
    return isinstance(node, ast.Name) and node.id == name


def _payload_keys(declarations, call, group, index):
    """Read keys at the selected index in literal test input, with local aliases."""
    cache = {}
    def literal_keys(node):
        if isinstance(node, ast.Name):
            return cache.get(node.id)
        if isinstance(node, ast.Dict) and all(_literal(k, str) is not None for k in node.keys):
            return {k.value: literal_keys(v) for k, v in zip(node.keys, node.values)}
        if isinstance(node, (ast.List, ast.Tuple)):
            return [literal_keys(elt) for elt in node.elts]
        return None

    for stmt in declarations:
        if any(not isinstance(n, (ast.Name, ast.Load, ast.Dict, ast.List, ast.Tuple, ast.Constant))
               for n in ast.walk(stmt.value)):
            return {}
        cache[stmt.targets[0].id] = literal_keys(stmt.value)
    result = {}
    for position, arg in enumerate(call.args):
        payload = literal_keys(arg)
        items = payload.get(group) if isinstance(payload, dict) else None
        if isinstance(items, list) and -len(items) <= index < len(items) and isinstance(items[index], dict):
            result[position] = frozenset(items[index])
    return result


def nominate(assertion, body, index, aliases, modules):
    """Read 'key in decoder(obj.field).get(group)[index]' after a call taking that object."""
    previous = body[index - 1]
    if not (isinstance(previous, ast.Expr) and isinstance(previous.value, ast.Call)
            and isinstance(assertion, ast.Compare) and len(assertion.ops) == 1
            and isinstance(assertion.ops[0], ast.In)):
        return None
    key = _literal(assertion.left, str)
    item = assertion.comparators[0]
    if key is None or not isinstance(item, ast.Subscript) or _literal(item.slice, int) is None:
        return None
    lookup = item.value
    if isinstance(lookup, ast.Subscript):
        group, read = _literal(lookup.slice, str), lookup.value
    elif (isinstance(lookup, ast.Call) and isinstance(lookup.func, ast.Attribute)
          and lookup.func.attr == "get" and len(lookup.args) == 1 and not lookup.keywords):
        group, read = _literal(lookup.args[0], str), lookup.func.value
    else:
        return None
    if (group is None or not isinstance(read, ast.Call) or len(read.args) != 1 or read.keywords
            or not isinstance(read.args[0], ast.Attribute) or not isinstance(read.args[0].value, ast.Name)):
        return None
    field = read.args[0]
    obj = field.value.id
    call = previous.value
    positions = [i for i, arg in enumerate(call.args) if _name(arg, obj)]
    if (len(positions) != 1 or call.keywords
            or not all(isinstance(arg, (ast.Name, ast.Constant)) for arg in call.args)):
        return None
    writer = resolve_symbol(qualified(call.func, aliases), modules)
    decoder = resolve_symbol(qualified(read.func, aliases), modules)
    if not writer or not decoder or writer[0] == decoder[0]:
        return None
    # Require a freshly constructed receiver. Only literal payload assignments may
    # occur between construction and the writer, excluding replacement of its setter.
    for start in reversed(range(index - 1)):
        stmt = body[start]
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)):
            return None
        if _name(stmt.targets[0], obj):
            if not isinstance(stmt.value, ast.Call):
                return None
            model = resolve_symbol(qualified(stmt.value.func, aliases), modules)
            if not model or any(
                isinstance(n, ast.Attribute) and isinstance(n.ctx, (ast.Store, ast.Del))
                or isinstance(n, ast.Call) and dotted(n.func).split(".")[-1] in {"setattr", "delattr"}
                for earlier in body[:start] for n in ast.walk(earlier)
            ):
                return None
            keys = _payload_keys(body[start + 1:index - 1], call, group, item.slice.value)
            if keys:
                return StateCheck(writer, decoder, model, positions[0], field.attr, group, key, call.lineno, keys)
            return None
        if not isinstance(stmt.value, (ast.Dict, ast.List, ast.Tuple)):
            return None
    return None


def _body(function):
    return [s for s in function.body if not (isinstance(s, ast.Expr) and _literal(s.value, str) is not None)]


def _single_definition(body, name):
    bindings = [stmt for stmt in body if name in _bound_names(stmt)]
    if len(bindings) == 1 and isinstance(bindings[0], (ast.ClassDef, ast.FunctionDef)):
        return bindings[0]
    return None


def _module_import(func, scope, aliases):
    head = dotted(func).split(".")[0]
    if (not head or any(p.arg == head for p in ast.walk(scope.args) if isinstance(p, ast.arg))
            or any(head in _bound_names(stmt) for stmt in scope.body)):
        return ""
    return qualified(func, aliases)


def _transparent_reader(reader, aliases, modules):
    if not isinstance(reader, ast.FunctionDef) or reader.decorator_list:
        return False
    parameters = reader.args.posonlyargs + reader.args.args
    statements = _body(reader)
    if not parameters or len(statements) != 1 or not isinstance(statements[0], ast.Return):
        return False
    call = statements[0].value
    if not isinstance(call, ast.Call) or len(call.args) != 1 or not _name(call.args[0], parameters[0].arg):
        return False
    target = _module_import(call.func, reader, aliases)
    if target not in {"json.loads", "simplejson.loads", "orjson.loads"} or resolve_symbol(target, modules):
        return False
    defaults = dict(zip((p.arg for p in reversed(parameters)), reversed(reader.args.defaults)))
    # Hooks can replace the decoded object. Only accept ordinary literal parser defaults.
    return all(kw.arg in {"encoding", "allow_nan", "object_hook"} and _name(kw.value, kw.arg)
               and isinstance(defaults.get(kw.arg), ast.Constant)
               and (kw.arg != "object_hook" or defaults[kw.arg].value is None) for kw in call.keywords)


def _delegated_write(writer, check):
    """Connect a literal key written on loop items to the same collection passed to the setter."""
    args = writer.args.posonlyargs + writer.args.args
    body = _body(writer)
    if check.argument >= len(args) or not body or not isinstance(body[-1], ast.Expr):
        return None
    subject = args[check.argument].arg
    call = body[-1].value
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            and _name(call.func.value, subject) and len(call.args) == 2 and not call.keywords
            and _literal(call.args[0], str) == check.group and isinstance(call.args[1], ast.Name)):
        return None
    collection = call.args[1].id
    if any(_name(n, subject) and isinstance(n.ctx, (ast.Store, ast.Del)) for n in ast.walk(writer)):
        return None
    if len(body) < 3:
        return None
    loop = body[1]
    if not (isinstance(loop, ast.For) and isinstance(loop.target, ast.Name)
            and _name(loop.iter, collection) and not loop.orelse):
        return None
    if not isinstance(body[0], ast.Assign) or len(body[0].targets) != 1:
        return None
    load = body[0].value
    if not (_name(body[0].targets[0], collection) and isinstance(load, ast.Call)
            and isinstance(load.func, ast.Attribute) and load.func.attr == "get"
            and isinstance(load.func.value, ast.Name) and 1 <= len(load.args) <= 2
            and _literal(load.args[0], str) == check.group and not load.keywords):
        return None
    payload = next((keys for pos, keys in check.payload_keys.items()
                    if pos < len(args) and args[pos].arg == load.func.value.id), None)
    if payload is None or check.key in payload:
        return None
    statements = loop.body
    if len(statements) == 1 and isinstance(statements[0], ast.If) and not statements[0].orelse:
        guard = statements[0].test
        if not (isinstance(guard, ast.Compare) and len(guard.ops) == 1 and isinstance(guard.ops[0], ast.In)
                and _literal(guard.left, str) in payload and _name(guard.comparators[0], loop.target.id)):
            return None
        statements = statements[0].body
    if len(statements) != 1 or not isinstance(statements[0], ast.Assign) or len(statements[0].targets) != 1:
        return None
    target = statements[0].targets[0]
    if not (isinstance(target, ast.Subscript) and _name(target.value, loop.target.id)
            and _literal(target.slice, str) == check.key):
        return None
    # Allow straight-line setup calls that do not read the collection or its payload.
    if (any(not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call) for stmt in body[2:-1])
            or any(isinstance(n, ast.Name) and n.id in {collection, loop.target.id, load.func.value.id}
                   for stmt in body[2:-1] for n in ast.walk(stmt))):
        return None
    return call.func.attr, call.lineno, statements[0].lineno


def _setter_stores_field(function, field, is_encoder):
    """Follow dict[key] = value to the JSON-serialized field on the same receiver."""
    if not isinstance(function, ast.FunctionDef) or function.decorator_list:
        return False
    args = function.args.posonlyargs + function.args.args
    body = _body(function)
    if len(args) != 3 or len(body) != 3 or not all(isinstance(s, ast.Assign) and len(s.targets) == 1 for s in body):
        return False
    receiver, key, value = (p.arg for p in args)
    bind, update, store = body
    binding, entry, dest = bind.targets[0], update.targets[0], store.targets[0]
    encode = store.value
    return (isinstance(binding, ast.Name) and isinstance(bind.value, ast.Attribute)
            and _name(bind.value.value, receiver) and isinstance(entry, ast.Subscript)
            and _name(entry.value, binding.id) and _name(entry.slice, key) and _name(update.value, value)
            and isinstance(dest, ast.Attribute) and _name(dest.value, receiver) and dest.attr == field
            and isinstance(encode, ast.Call) and is_encoder(encode.func)
            and len(encode.args) == 1 and _name(encode.args[0], binding.id) and not encode.keywords)


def apply_checked_writers(pending, modules, read_sources):
    """Replace an observer-only link after verifying the writer, receiver and setter at the pin."""
    if not pending:
        return

    @lru_cache(maxsize=None)
    def source(path):
        text = dict(read_sources([path])).get(path)
        try:
            body = ast.parse(text).body
        except (SyntaxError, UnicodeError, TypeError, ValueError, RecursionError):
            return [], {}
        return body, static_imports(body, path)

    def definition(ref):
        path, symbol = ref
        head = module_symbol_head(path, symbol, modules)
        body, imports = source(path)
        node = _single_definition(body, head)
        return node, imports

    def is_encoder(func, setter, setter_path, decoder):
        symbol = _module_import(func, setter, source(setter_path)[1])
        external = {"json.dumps", "simplejson.dumps", "orjson.dumps"}
        if symbol in external and not resolve_symbol(symbol, modules):
            return True
        ref = resolve_symbol(symbol, modules)
        if not ref or ref != (decoder[0], decoder[1].rsplit(".", 1)[0] + ".dumps"):
            return False
        function, aliases = definition(ref)
        if not isinstance(function, ast.FunctionDef) or function.decorator_list or not function.args.args:
            return False
        arg = function.args.args[0].arg

        parameters = function.args.posonlyargs + function.args.args
        defaults = dict(zip((p.arg for p in reversed(parameters)), reversed(function.args.defaults)))

        def safe_option(name, value):
            if isinstance(value, ast.Name) and value.id == name:
                value = defaults.get(name)
            if isinstance(value, ast.Constant):
                if name in {"allow_nan", "ignore_nan", "sort_keys", "ensure_ascii"}:
                    return type(value.value) is bool
                if name == "encoding":
                    return value.value in (None, "utf-8", "UTF-8")
                return name in {"cls", "separators", "indent", "default"} and value.value is None
            # Standard encoders use default only for values they cannot encode natively.
            return (name == "default" and isinstance(value, ast.Name)
                    and isinstance(_single_definition(source(ref[0])[0], value.id), ast.FunctionDef))

        def serializes(expr, options_name=None):
            target = _module_import(expr.func, function, aliases) if isinstance(expr, ast.Call) else ""
            if not (target in external and not resolve_symbol(target, modules)
                    and len(expr.args) == 1 and _name(expr.args[0], arg)):
                return False
            if options_name is not None:
                return len(expr.keywords) == 1 and expr.keywords[0].arg is None and _name(expr.keywords[0].value, options_name)
            return all(kw.arg and safe_option(kw.arg, kw.value) for kw in expr.keywords)

        body = _body(function)
        if len(body) == 1 and isinstance(body[0], ast.Return):
            return serializes(body[0].value)
        # A wrapper can initialise a literal option map and retry after an encoding error.
        if len(body) != 4 or not isinstance(body[2], ast.Try) or not isinstance(body[3], ast.Return):
            return False
        init, options, attempt, final = body
        result = final.value.id if isinstance(final.value, ast.Name) else None
        if not (isinstance(init, ast.Assign) and len(init.targets) == 1 and _name(init.targets[0], result)
                and _literal(init.value, str) == "" and isinstance(options, (ast.Assign, ast.AnnAssign))):
            return False
        targets = options.targets if isinstance(options, ast.Assign) else [options.target]
        if len(targets) != 1 or not isinstance(targets[0], ast.Name) or not isinstance(options.value, ast.Dict):
            return False
        options_name = targets[0].id
        if (len({arg, options_name, result}) != 3 or not all(
                safe_option(_literal(k, str), v) for k, v in zip(options.value.keys, options.value.values))):
            return False

        def writes_result(stmt):
            return (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and _name(stmt.targets[0], result)
                    and serializes(stmt.value, options_name))

        if (attempt.orelse or attempt.finalbody or len(attempt.body) != 1 or not writes_result(attempt.body[0])
                or len(attempt.handlers) != 1):
            return False
        handler = attempt.handlers[0]
        if not (_name(handler.type, "UnicodeDecodeError") and handler.name is None and len(handler.body) == 2
                and writes_result(handler.body[1])):
            return False
        change = handler.body[0]
        if not (isinstance(change, ast.Assign) and len(change.targets) == 1 and isinstance(change.value, ast.Constant)
                and change.value.value is None and isinstance(change.targets[0], ast.Subscript)):
            return False
        dest = change.targets[0]
        return _name(dest.value, options_name) and _literal(dest.slice, str) == "encoding"

    def inherited_setter(model, path, name):
        # Inspect pinned ancestor declarations for competing implementations. Require
        # a supported direct provider. External ancestors have no inspectable source.
        queue = [(model, path, 0)]
        seen, providers = set(), {}
        direct = False
        while queue:
            current, current_path, depth = queue.pop()
            if (current_path, current.name) in seen:
                continue
            seen.add((current_path, current.name))
            if any(name in _bound_names(stmt) for stmt in current.body):
                member = _single_definition(current.body, name)
                if not isinstance(member, ast.FunctionDef):
                    return path, None
                providers[current_path, current.name] = (current_path, member)
                direct |= depth <= 1
                continue
            for base in current.bases:
                if isinstance(base, ast.Subscript):
                    base = base.value
                body, imports = source(current_path)
                ref = resolve_symbol(qualified(base, imports), modules)
                parent = definition(ref)[0] if ref else _single_definition(body, dotted(base))
                if isinstance(parent, ast.ClassDef) and not parent.decorator_list and not parent.keywords:
                    queue.append((parent, ref[0] if ref else current_path, depth + 1))
                elif depth == 0 or isinstance(parent, ast.ClassDef):
                    return path, None
        if direct and len(providers) == 1:
            return next(iter(providers.values()))
        return path, None

    for row, check in pending:
        if (row["module"], row["symbol"]) != check.decoder:
            continue
        reader, imports = definition(check.decoder)
        if not _transparent_reader(reader, imports, modules) or check.decoder[1].rsplit(".", 1)[-1] != reader.name:
            continue
        writer, _ = definition(check.writer)
        if isinstance(writer, ast.ClassDef) and not writer.decorator_list and not writer.keywords:
            if (check.writer[1].split(".")[-2] != writer.name
                    or any("staticmethod" in _bound_names(stmt) for stmt in [*source(check.writer[0])[0], *writer.body])):
                continue
            writer = _single_definition(writer.body, check.writer[1].rsplit(".", 1)[-1])
            if not isinstance(writer, ast.FunctionDef) or [dotted(d) for d in writer.decorator_list] != ["staticmethod"]:
                continue
        elif (not isinstance(writer, ast.FunctionDef) or writer.decorator_list
              or check.writer[1].rsplit(".", 1)[-1] != writer.name):
            continue
        write = _delegated_write(writer, check)
        if not write:
            continue
        setter_name, invocation_line, key_line = write
        model, _ = definition(check.model)
        if (not isinstance(model, ast.ClassDef) or model.decorator_list or model.keywords
                or check.model[1].rsplit(".", 1)[-1] != model.name):
            continue
        setter_path, setter = inherited_setter(model, check.model[0], setter_name)
        if not _setter_stores_field(setter, check.field, lambda func: is_encoder(func, setter, setter_path, check.decoder)):
            continue
        row.update(module=check.writer[0], symbol=check.writer[1], evidence_kind="checked_state_writer",
                   observer_module=check.decoder[0], observer_symbol=check.decoder[1],
                   checked_field=check.field, checked_group=check.group, checked_key=check.key,
                   writer_call_line=check.call_line, writer_key_line=key_line, writer_setter_line=invocation_line,
                   setter_path=setter_path, setter_line=setter.lineno)
