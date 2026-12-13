"""Keep framework and adapter dependencies out of application scenarios."""

import ast
from pathlib import Path


def test_dependency_direction():
    root = Path(__file__).resolve().parents[2]
    forbidden = {
        'infrastructure', 'presentation', 'bootstrap', 'aiogram', 'celery',
        'sqlalchemy', 'asyncpg', 'boto3', 'elasticsearch', 'pydantic_settings',
    }
    for layer in ('domain', 'application'):
        for path in (root / layer).rglob('*.py'):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [node.module or '']
                else:
                    continue
                for module in modules:
                    assert module.split('.')[0] not in forbidden, f'{path}: {module}'
                    assert module != 'urbex_shared.catalog', f'{path}: SQLAlchemy schema imported into {layer}'
                    if layer == 'domain':
                        assert module.split('.')[0] != 'application', f'{path}: {module}'


def test_shared_domain_has_no_adapter_dependencies():
    import urbex_shared.domain

    path = Path(urbex_shared.domain.__file__)
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or '']
        else:
            continue
        for module in modules:
            assert module.split('.')[0] not in {
                'sqlalchemy', 'aiogram', 'celery', 'infrastructure', 'catalog',
            }, f'{path}: {module}'
