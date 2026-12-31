from pydantic import AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix='URBEX_', extra='ignore')
    database_url: str = 'postgresql+psycopg2://urbex:local-only@localhost:5432/urbex'
    origin: str = 'http://localhost:3100'
    secure_cookie: bool = False
    session_hours: int = 168
    s3_endpoint: str = 'http://localhost:59000'
    s3_access_key: str = 'local-minio'
    s3_secret_key: str = 'local-minio-change-me'
    s3_bucket: str = 'urbex-private'
    telegram_bot_token: str = ''
    telegram_bot_username: str = ''
    elasticsearch_url: str = ''
    elasticsearch_index: str = 'urbex_places_v1'
    elasticsearch_user: str = 'elastic'
    elasticsearch_password: str = ''
    geocoder_url: str = ''
    searxng_url: str = ''
    semantic_url: str = ''
    vk_access_token: str = ''
    renovation_sync_enabled: bool = True
    renovation_renradar_enabled: bool = False
    renovation_feed_url: str = ''
    renovation_geocoder_url: str = ''
    environment: str = 'development'

    @field_validator('origin')
    @classmethod
    def normalize_origin(cls, value: str) -> str:
        url = AnyHttpUrl(value.strip())
        if (url.username is not None or url.password is not None
                or url.path not in (None, '', '/')
                or url.query is not None or url.fragment is not None):
            raise ValueError('URBEX_ORIGIN must contain only scheme, host and optional port')
        # A browser Origin has no trailing slash; normalize the configured URL,
        # while keeping the request's Origin comparison strict.
        return str(url).rstrip('/')

    def validate_runtime(self):
        if self.environment == 'production' and (not self.secure_cookie or not self.origin.startswith('https://')):
            raise ValueError('Production requires HTTPS origin and Secure cookies')
