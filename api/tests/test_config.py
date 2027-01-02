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


def test_additional_origins_are_explicit_and_normalized(monkeypatch):
    monkeypatch.setenv('URBEX_ADDITIONAL_ORIGINS', '["http://LOCALHOST:3100/", "https://APP.example:443/", "http://localhost:3100"]')
    config = Settings(origin='https://tunnel.example')
    assert config.additional_origins == ['http://localhost:3100', 'https://app.example']
    assert config.allowed_origins == {'https://tunnel.example', 'http://localhost:3100', 'https://app.example'}
    assert Settings(origin='https://tunnel.example', additional_origins=[]).allowed_origins == {'https://tunnel.example'}


@pytest.mark.parametrize('value', ['*', 'https://*.example.com', 'null', 'https://app.example/path', 'https://user:password@app.example', ''])
def test_additional_origins_reject_invalid_values(value):
    with pytest.raises(ValidationError):
        Settings(additional_origins=[value])


def test_production_rejects_http_additional_origin():
    config = Settings(origin='https://app.example', additional_origins=['http://localhost:3100'],
                      environment='production', secure_cookie=True)
    with pytest.raises(ValueError, match='HTTPS'):
        config.validate_runtime()
