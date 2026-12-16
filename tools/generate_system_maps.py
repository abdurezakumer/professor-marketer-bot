from __future__ import annotations

import ast
import builtins
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOTS = (ROOT / "app", ROOT / "api")
DOCS = ROOT / "docs"
MIGRATIONS = ROOT / "migrations"
BUILTINS = set(dir(builtins))
DB_METHODS = {"select", "insert", "update", "upsert", "delete"}
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "request"}
TELEGRAM_METHODS = {
    "send_message", "send_photo", "send_document", "send_video", "send_audio", "send_media_group",
    "get_me", "get_chat", "get_chat_member", "copy_message", "delete_message", "set_my_commands",
    "answer_callback_query", "edit_message_text", "edit_message_reply_markup",
}


@dataclass
class Symbol:
    module: str
    qualified_name: str
    name: str
    kind: str
    path: Path
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
    parent_class: str | None = None
    calls: set[str] = field(default_factory=set)
    unresolved_calls: set[str] = field(default_factory=set)
    callers: set[str] = field(default_factory=set)
    tables: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    rpcs: set[str] = field(default_factory=set)
    external_calls: set[str] = field(default_factory=set)
    handlers: set[str] = field(default_factory=set)
    exceptions: set[str] = field(default_factory=set)
    raises: set[str] = field(default_factory=set)
    dependencies: set[str] = field(default_factory=set)
    prerequisites: set[str] = field(default_factory=set)
    event_routes: set[str] = field(default_factory=set)


class DefinitionVisitor(ast.NodeVisitor):
    def __init__(self, module: str, path: Path) -> None:
        self.module = module
        self.path = path
        self.stack: list[str] = []
        self.class_stack: list[str] = []
        self.symbols: list[Symbol] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        qualified = ".".join([self.module, *self.stack, node.name])
        self.symbols.append(Symbol(self.module, qualified, node.name, "class", self.path, node))
        self.stack.append(node.name)
        self.class_stack.append(node.name)
        self.generic_visit(node)
        self.class_stack.pop()
        self.stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node, "function")

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node, "async function")

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, kind: str) -> None:
        qualified = ".".join([self.module, *self.stack, node.name])
        owner = ".".join([self.module, *self.stack]) if self.class_stack else None
        self.symbols.append(Symbol(self.module, qualified, node.name, kind, self.path, node, owner))
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()


def parse_symbols() -> list[Symbol]:
    output: list[Symbol] = []
    for source_root in SOURCE_ROOTS:
        for path in sorted(source_root.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            module = ".".join(path.relative_to(ROOT).with_suffix("").parts)
            visitor = DefinitionVisitor(module, path)
            visitor.visit(tree)
            output.extend(visitor.symbols)
    return output


def direct_nodes(root: ast.AST) -> Iterable[ast.AST]:
    """Walk one definition body without accidentally assigning nested bodies to it."""
    stack = list(ast.iter_child_nodes(root))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _constant_string(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        parts = [node.func.attr]
        value = node.func.value
        while isinstance(value, ast.Attribute):
            parts.append(value.attr)
            value = value.value
        if isinstance(value, ast.Name):
            parts.append(value.id)
        return ".".join(reversed(parts))
    return ast.unparse(node.func)


def _imports(tree: ast.Module) -> tuple[dict[str, str], dict[str, str]]:
    names: dict[str, str] = {}
    modules: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                names[alias.asname or alias.name] = f"{module}.{alias.name}".strip(".")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                modules[alias.asname or alias.name.split(".")[0]] = alias.name
    return names, modules


def analyze_symbols(symbols: list[Symbol]) -> None:
    by_name: dict[str, list[Symbol]] = defaultdict(list)
    by_qualified = {symbol.qualified_name: symbol for symbol in symbols}
    class_methods: dict[str, dict[str, Symbol]] = defaultdict(dict)
    for symbol in symbols:
        by_name[symbol.name].append(symbol)
        if symbol.kind.endswith("function") and symbol.parent_class:
            class_methods[symbol.parent_class][symbol.name] = symbol

    tree_cache: dict[Path, ast.Module] = {}
    imports_cache: dict[Path, tuple[dict[str, str], dict[str, str]]] = {}
    for symbol in symbols:
        if symbol.path not in tree_cache:
            tree_cache[symbol.path] = ast.parse(symbol.path.read_text(encoding="utf-8"))
            imports_cache[symbol.path] = _imports(tree_cache[symbol.path])
        local_imports, module_imports = imports_cache[symbol.path]
        body_nodes = list(direct_nodes(symbol.node))
        used_names = {node.id for node in body_nodes if isinstance(node, ast.Name)}
        for alias, target_name in local_imports.items():
            if alias in used_names:
                symbol.dependencies.add(target_name)
        for alias, target_module in module_imports.items():
            if alias in used_names:
                symbol.dependencies.add(target_module)
        for node in body_nodes:
            if isinstance(node, ast.ExceptHandler) and node.type:
                symbol.exceptions.add(ast.unparse(node.type))
            if isinstance(node, ast.Raise) and node.exc:
                symbol.raises.add(ast.unparse(node.exc.func if isinstance(node.exc, ast.Call) else node.exc))
            if isinstance(node, ast.If) and any(isinstance(child, ast.Raise) for child in ast.walk(node) if child is not node):
                symbol.prerequisites.add(f"`{ast.unparse(node.test)}`")
            if not isinstance(node, ast.Call):
                continue
            call_name = _call_name(node)
            base = call_name.split(".")[-1]
            target: Symbol | None = None
            if isinstance(node.func, ast.Name):
                if node.func.id in local_imports:
                    target = by_qualified.get(local_imports[node.func.id])
                elif node.func.id not in BUILTINS:
                    candidates = by_name.get(node.func.id, [])
                    target = candidates[0] if len(candidates) == 1 else None
            elif isinstance(node.func, ast.Attribute):
                receiver = node.func.value
                if isinstance(receiver, ast.Name) and receiver.id in {"self", "cls"} and symbol.parent_class:
                    target = class_methods.get(symbol.parent_class, {}).get(node.func.attr)
                elif isinstance(receiver, ast.Name) and receiver.id in module_imports:
                    target = by_qualified.get(f"{module_imports[receiver.id]}.{node.func.attr}")
                elif isinstance(receiver, ast.Name) and receiver.id in local_imports:
                    target = by_qualified.get(f"{local_imports[receiver.id]}.{node.func.attr}")
            if target:
                symbol.calls.add(target.qualified_name)
                target.callers.add(symbol.qualified_name)
            elif base not in BUILTINS:
                symbol.unresolved_calls.add(call_name)

            if base == "table" and node.args:
                table = _constant_string(node.args[0])
                if table:
                    symbol.tables[table].add("access")
            if base == "rpc" and node.args:
                rpc_name = _constant_string(node.args[0])
                if rpc_name:
                    symbol.rpcs.add(rpc_name)
            if base in {"add_handler", "add_error_handler"}:
                route_kind = base
                for arg in node.args:
                    if isinstance(arg, ast.Name):
                        candidates = by_name.get(arg.id, [])
                        target_handler = next((candidate for candidate in candidates if candidate.kind.endswith("function")), None)
                        if target_handler:
                            symbol.handlers.add(target_handler.qualified_name)
                            symbol.calls.add(target_handler.qualified_name)
                            target_handler.callers.add(symbol.qualified_name)
                        continue
                    if not isinstance(arg, ast.Call):
                        continue
                    route_kind = _call_name(arg).split(".")[-1]
                    for nested in ast.walk(arg):
                        if isinstance(nested, ast.Name):
                            candidates = by_name.get(nested.id, [])
                            target_handler = next((candidate for candidate in candidates if candidate.kind.endswith("function")), None)
                            if target_handler:
                                symbol.handlers.add(target_handler.qualified_name)
                                symbol.calls.add(target_handler.qualified_name)
                                target_handler.callers.add(symbol.qualified_name)
                pattern = next((keyword.value for arg in node.args if isinstance(arg, ast.Call) for keyword in arg.keywords if keyword.arg == "pattern"), None)
                command = next((_constant_string(arg) for arg in node.args[0].args if _constant_string(arg)), None) if node.args and isinstance(node.args[0], ast.Call) else None
                if pattern or command:
                    route_value = _constant_string(pattern) if pattern else command
                elif node.args and isinstance(node.args[0], ast.Call) and node.args[0].args:
                    route_value = ast.unparse(node.args[0].args[0])
                else:
                    route_value = "Telegram error event" if base == "add_error_handler" else "Update event"
                symbol.event_routes.add(f"{route_kind}: {route_value}")
            if base in TELEGRAM_METHODS and ("bot" in call_name or "telegram" in call_name):
                symbol.external_calls.add(call_name)
            if base in HTTP_METHODS and any(marker in call_name.casefold() for marker in ("httpx", "requests", "session", "check_et", "api_client")):
                symbol.external_calls.add(call_name)
            if base in {"generate_structured", "responses", "models", "images"}:
                symbol.external_calls.add(call_name)

        docstring = ast.get_docstring(symbol.node)
        if docstring:
            symbol.name = symbol.name  # Preserve the original symbol while documenting its docstring below.


def _purpose(symbol: Symbol) -> str:
    docstring = ast.get_docstring(symbol.node)
    if docstring:
        return docstring.splitlines()[0].strip()
    name = symbol.name.lstrip("_").replace("_", " ")
    if symbol.kind == "class":
        return f"Defines the {name} component; see its methods for operations."
    actions = {
        "show": "Displays", "render": "Formats", "get": "Retrieves", "load": "Loads", "fetch": "Fetches",
        "list": "Lists", "search": "Searches", "create": "Creates", "build": "Builds", "make": "Builds",
        "format": "Formats", "parse": "Parses", "validate": "Validates", "check": "Checks", "set": "Sets",
        "save": "Saves", "update": "Updates", "delete": "Deletes", "remove": "Removes", "process": "Processes",
        "handle": "Handles", "run": "Runs", "register": "Registers", "notify": "Sends a notification for",
        "send": "Sends", "claim": "Claims", "mark": "Marks", "begin": "Begins", "finish": "Finishes",
        "cancel": "Cancels", "resolve": "Resolves", "approve": "Approves", "reject": "Rejects", "test": "Tests",
        "encrypt": "Encrypts", "decrypt": "Decrypts", "calculate": "Calculates", "is": "Checks whether",
        "require": "Enforces", "ensure": "Ensures", "activate": "Activates", "end": "Ends", "complete": "Completes",
        "start": "Starts", "stop": "Stops", "record": "Records", "capture": "Captures", "attribute": "Attributes",
        "accept": "Accepts", "decide": "Records a decision for", "submit": "Submits", "review": "Reviews",
        "reconcile": "Reconciles", "retry": "Retries", "recover": "Recovers", "purge": "Purges",
        "command": "Handles", "services": "Provides", "repo": "Returns", "button": "Creates", "back": "Builds",
    }
    verb, _, rest = name.partition(" ")
    action = actions.get(verb, "Supports")
    subject = rest or name
    return f"{action} {subject} in the {symbol.module.removeprefix('app.')} module."


def _signature(symbol: Symbol) -> str:
    if isinstance(symbol.node, ast.ClassDef):
        values = [ast.unparse(base) for base in symbol.node.bases]
        values.extend(ast.unparse(keyword) for keyword in symbol.node.keywords)
        return ", ".join(values)
    node = symbol.node
    return ast.unparse(node.args)


def _return_summary(symbol: Symbol) -> str:
    if not isinstance(symbol.node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return "Class object."
    annotation = ast.unparse(symbol.node.returns) if symbol.node.returns else "not annotated"
    values: list[str] = []
    for child in direct_nodes(symbol.node):
        if isinstance(child, ast.Return):
            values.append(ast.unparse(child.value) if child.value else "None")
    examples = ", ".join(dict.fromkeys(values))
    if len(examples) > 150:
        examples = examples[:147] + "..."
    return f"`{annotation}`; return expressions: `{examples or 'implicit/conditional'}`."


def _collect_table_operations(symbol: Symbol) -> None:
    nodes = list(direct_nodes(symbol.node))
    for node in nodes:
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr not in DB_METHODS:
            continue
        if not node.args and node.func.attr != "delete":
            continue
        receiver = node.func.value
        while isinstance(receiver, (ast.Attribute, ast.Call)):
            if isinstance(receiver, ast.Call) and isinstance(receiver.func, ast.Attribute) and receiver.func.attr == "table" and receiver.args:
                table_name = _constant_string(receiver.args[0])
                if table_name:
                    symbol.tables[table_name].add(node.func.attr.upper())
                break
            receiver = receiver.func.value if isinstance(receiver, ast.Call) else receiver.value
    for table, operations in list(symbol.tables.items()):
        if operations == {"access"}:
            symbol.tables[table] = {"read/write operation not statically classified"}


def _format_symbol(symbol: Symbol, all_symbols: dict[str, Symbol]) -> list[str]:
    _collect_table_operations(symbol)
    relative = symbol.path.relative_to(ROOT).as_posix()
    line = symbol.node.lineno
    purpose = _purpose(symbol).replace("\n", " ")
    lines = [
        f"### `{symbol.qualified_name}`",
        f"- **File / purpose:** [{relative}:{line}](../{relative}#L{line}) — {purpose}",
        f"- **Inputs:** `{_signature(symbol) or 'none'}`",
        f"- **Output:** {_return_summary(symbol)}",
    ]
    lines.append("- **Calls:** " + (", ".join(f"`{name}`" for name in sorted(symbol.calls)) or "no statically resolved internal call"))
    lines.append("- **Called by:** " + (", ".join(f"`{name}`" for name in sorted(symbol.callers)) or "no static caller found; inspect framework registration, CLI entry points, or callbacks"))
    lines.append("- **Database:** " + (", ".join(f"`{name}` ({', '.join(sorted(ops))})" for name, ops in sorted(symbol.tables.items())) or "no direct table access") + (f"; RPC: {', '.join(f'`{name}`' for name in sorted(symbol.rpcs))}" if symbol.rpcs else ""))
    lines.append("- **External interfaces:** " + (", ".join(f"`{name}`" for name in sorted(symbol.external_calls)) or "none directly detected"))
    lines.append("- **Dependencies / prerequisites:** " + (", ".join(f"`{name}`" for name in sorted(symbol.dependencies)) or "no direct imported dependency") + ("; guards " + ", ".join(sorted(symbol.prerequisites)) if symbol.prerequisites else ""))
    event_text = "; ".join([
        *(f"listens via {route}" for route in sorted(symbol.event_routes)),
        *(f"registers `{name}`" for name in sorted(symbol.handlers)),
    ])
    error_text = "; ".join([
        *(f"catches {name}" for name in sorted(symbol.exceptions)),
        *(f"may raise {name}" for name in sorted(symbol.raises)),
    ])
    lines.append("- **Events / errors:** " + "; ".join([
        event_text or "no framework event registration",
        error_text or "no local `except`/`raise` captured",
    ]))
    if symbol.unresolved_calls:
        calls = sorted(symbol.unresolved_calls)
        lines.append("- **Framework / dynamic calls:** " + ", ".join(f"`{name}`" for name in calls[:15]) + (f" (+{len(calls)-15} more)" if len(calls) > 15 else ""))
    return lines


def _write_function_map(symbols: list[Symbol]) -> None:
    by_path: dict[Path, list[Symbol]] = defaultdict(list)
    for symbol in symbols:
        by_path[symbol.path].append(symbol)
    lines = [
        "# Function Relationship Map",
        "",
        "This map is generated by `tools/generate_system_maps.py` from the Python AST. It includes every class, function, and method in `app/` and `api/`. Call edges are static evidence: callback registration, reflection, external SQL function calls, and provider SDK behavior can add runtime edges that static name resolution cannot prove. Return expressions and database verb classification are also approximations; consult the linked source for authoritative behavior.",
        "",
        f"**Inventory:** {sum(len(items) for items in by_path.values())} definitions across {len(by_path)} Python files.",
        "",
    ]
    for path in sorted(by_path):
        relative = path.relative_to(ROOT).as_posix()
        lines.extend([f"## `{relative}`", ""])
        symbols_in_file = sorted(by_path[path], key=lambda item: (item.node.lineno, item.qualified_name))
        for symbol in symbols_in_file:
            lines.extend(_format_symbol(symbol, {s.qualified_name: s for s in symbols}))
            lines.append("")
    (DOCS / "FUNCTION_RELATIONSHIP_MAP.md").write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _sql_table_blocks(text: str) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = []
    pattern = re.compile(r"create\s+table\s+(?:if\s+not\s+exists\s+)?(?:public\.)?([a-zA-Z_][\w]*)\s*\(", re.I)
    for match in pattern.finditer(text):
        start = match.end()
        depth = 1
        quote = False
        i = start
        while i < len(text) and depth:
            char = text[i]
            if char == "'":
                if quote and i + 1 < len(text) and text[i + 1] == "'":
                    i += 2
                    continue
                quote = not quote
            elif not quote:
                if char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1
            i += 1
        if depth == 0:
            blocks.append((match.group(1), text[start:i - 1]))
    return blocks


def _write_database_map() -> None:
    created: dict[str, str] = {}
    references: dict[str, set[str]] = defaultdict(set)
    triggers: list[str] = []
    rpcs: dict[str, str] = {}
    for path in sorted(MIGRATIONS.glob("*.sql")):
        text = path.read_text(encoding="utf-8")
        for table, block in _sql_table_blocks(text):
            created.setdefault(table, path.name)
            for ref in re.finditer(r"references\s+(?:public\.)?([a-zA-Z_][\w]*)\s*\(([^)]+)\)", block, re.I):
                references[table].add(f"{ref.group(1)}({ref.group(2).strip()})")
        for match in re.finditer(r"create\s+(?:or\s+replace\s+)?function\s+(?:public\.)?([a-zA-Z_][\w]*)\s*\(", text, re.I):
            rpcs.setdefault(match.group(1), path.name)
        for match in re.finditer(r"create\s+trigger\s+([\w]+).*?\s+on\s+(?:public\.)?([\w]+).*?execute\s+function\s+(?:public\.)?([\w]+)", text, re.I | re.S):
            triggers.append(f"`{match.group(1)}` on `{match.group(2)}` → `{match.group(3)}` ({path.name})")

    lines = [
        "# Database Relationships",
        "",
        "The numbered SQL migrations are the schema source of truth. This inventory scans `migrations/*.sql`; it does not connect to or alter a live Supabase project. Apply migrations in numeric order. Column additions, RLS grants, and RPC bodies may be introduced in later migrations than a table's first creation.",
        "",
        f"**Tables discovered:** {len(created)}. **SQL functions discovered:** {len(rpcs)}.",
        "",
        "## Tables and declared foreign keys",
        "",
    ]
    for table in sorted(created):
        fks = sorted(references.get(table, set()))
        relationship = ", ".join(f"→ `{item}`" for item in fks) if fks else "no inline FK found in its create statement"
        lines.append(f"- `{table}` — created in `{created[table]}`; {relationship}.")
    lines.extend(["", "## Database triggers", ""])
    lines.extend(f"- {trigger}" for trigger in sorted(set(triggers)))
    if not triggers:
        lines.append("- No `CREATE TRIGGER` declarations were detected.")
    lines.extend(["", "## SQL functions / RPC endpoints", ""])
    for name, migration in sorted(rpcs.items()):
        lines.append(f"- `{name}` — defined in `{migration}`; application callers and RPC payloads are listed in [Function Relationship Map](FUNCTION_RELATIONSHIP_MAP.md).")
    lines.extend([
        "",
        "## Data-flow notes",
        "",
        "- Application reads and writes use the Supabase service-role client. Telegram Mini App authorization and Telegram user/admin authorization are enforced in the application before sensitive RPCs are called; service-role RLS bypass makes those checks especially important.",
        "- Financial operations that must be atomic are implemented as PostgreSQL functions: wallet top-ups, referral attribution/rewards/withdrawals, quoted project coin payments, and publication/CRM job claims.",
        "- Durable queues have claim/lease or retry state in Supabase. See the migrations and workflow map for the table→worker edges.",
    ])
    (DOCS / "DATABASE_RELATIONSHIPS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    DOCS.mkdir(exist_ok=True)
    symbols = parse_symbols()
    analyze_symbols(symbols)
    _write_function_map(symbols)
    _write_database_map()
    print(f"Wrote maps for {len(symbols)} Python definitions.")


if __name__ == "__main__":
    main()
