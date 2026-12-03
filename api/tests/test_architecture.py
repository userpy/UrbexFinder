import ast
from importlib.util import resolve_name
from pathlib import Path


def test_dependency_direction():
    root = Path(__file__).parents[1]
    for layer in ('domain', 'application', 'presentation'):
        layer_path = root / layer
        assert layer_path.is_dir(), f'Missing architecture layer: {layer_path}'
        for path in layer_path.rglob('*.py'):
            for node in ast.walk(ast.parse(path.read_text())):
                imports = [node.module or ''] if isinstance(node, ast.ImportFrom) else [n.name for n in node.names] if isinstance(node, ast.Import) else []
                for module in imports:
                    forbidden = ['sqlalchemy', 'infrastructure', 'bootstrap']
                    if layer in ('domain', 'application'):
                        forbidden += ['fastapi', 'presentation']
                    assert not any(module == name or module.startswith(name+'.') for name in forbidden), f'{path}: {module}'


def test_osint_modules_have_no_eager_import_cycles_or_facade_dependencies():
    root = Path(__file__).parents[1]
    modules = {
        '.'.join(path.relative_to(root).with_suffix('').parts): ast.parse(path.read_text())
        for path in (root / 'infrastructure/osint').rglob('*.py')
        if path.name != '__init__.py'
    }
    graph = {}
    for name, tree in modules.items():
        dependencies = set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                dependencies.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                target = '.' * node.level + (node.module or '')
                dependencies.add(resolve_name(target, name.rsplit('.', 1)[0]))
        graph[name] = dependencies & modules.keys()
        assert 'infrastructure.osint.service' not in graph[name], name

    visited = set()

    def visit(name, path):
        assert name not in path, ' -> '.join((*path, name))
        if name in visited:
            return
        for dependency in graph[name]:
            visit(dependency, (*path, name))
        visited.add(name)

    for name in graph:
        visit(name, ())
