import pytest
from pydantic import ValidationError

from bootstrap.config import Settings


@pytest.mark.parametrize(('value', 'expected'), [
    ('http://localhost:3100', 'http://localhost:3100'),
    ('https://app.example/', 'https://app.example'),
    (' https://APP.example:443/ ', 'https://app.example'),
    ('https://app.example:8443/', 'https://app.example:8443'),
    ('http://[::1]:3100/', 'http://[::1]:3100'),
])
def test_origin_normalization(value, expected):
    assert Settings(origin=value).origin == expected


@pytest.mark.parametrize('value', [
    'app.example/',
    'ftp://app.example',
    'https://app.example/app',
    'https://app.example/?token=secret',
    'https://app.example/#fragment',
    'https://user:password@app.example/',
    'null',
    '',
])
def test_origin_rejects_non_origin_urls(value):
    with pytest.raises(ValidationError):
        Settings(origin=value)


def test_production_still_requires_https():
    config = Settings(origin='http://app.example/', environment='production', secure_cookie=True)
    with pytest.raises(ValueError, match='HTTPS'):
        config.validate_runtime()
