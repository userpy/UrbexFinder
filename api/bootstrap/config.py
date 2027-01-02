from pydantic import AnyHttpUrl, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix='URBEX_', extra='ignore')
    database_url: str = 'postgresql+psycopg2://urbex:local-only@localhost:5432/urbex'
    origin: str = 'http://localhost:3100'
    additional_origins: list[str] = Field(default_factory=list)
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
    rabbitmq_user: str = Field(default='', validation_alias='RABBITMQ_USER')
    rabbitmq_password: str = Field(default='', validation_alias='RABBITMQ_PASSWORD')
    rabbitmq_host: str = Field(default='rabbitmq', validation_alias='RABBITMQ_HOST')
    rabbitmq_port: int = Field(default=5672, ge=1, le=65535, validation_alias='RABBITMQ_PORT')
    rabbitmq_vhost: str = Field(default='/', validation_alias='RABBITMQ_VHOST')
    rabbitmq_max_retry_attempts: int = Field(default=3, ge=0, validation_alias='RABBITMQ_MAX_RETRY_ATTEMPTS')
    rabbitmq_retry_delay_ms: int = Field(default=5000, gt=0, validation_alias='RABBITMQ_RETRY_DELAY_MS')
    rabbitmq_connection_max_attempts: int = Field(default=10, ge=1, validation_alias='RABBITMQ_CONNECTION_MAX_ATTEMPTS')
    renovation_sync_enabled: bool = True
    renovation_mosmap_enabled: bool = True
    renovation_renradar_enabled: bool = False
    renovation_feed_url: str = ''
    renovation_geocoder_url: str = ''
    environment: str = 'development'

    @field_validator('origin')
    @classmethod
    def normalize_origin(cls, value: str) -> str:
        url = AnyHttpUrl(value.strip())
        if (url.username is not None or url.password is not None
                or '*' in (url.host or '')
                or url.path not in (None, '', '/')
                or url.query is not None or url.fragment is not None):
            raise ValueError('URBEX_ORIGIN must contain only scheme, host and optional port')
        # A browser Origin has no trailing slash; normalize the configured URL,
        # while keeping the request's Origin comparison strict.
        return str(url).rstrip('/')

    @field_validator('additional_origins')
    @classmethod
    def normalize_additional_origins(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(cls.normalize_origin(value) for value in values))

    @property
    def allowed_origins(self) -> frozenset[str]:
        return frozenset((self.origin, *self.additional_origins))

    def validate_runtime(self):
        if self.environment == 'production' and (not self.secure_cookie or any(
                not origin.startswith('https://') for origin in self.allowed_origins)):
            raise ValueError('Production requires HTTPS origin and Secure cookies')
