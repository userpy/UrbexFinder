"""Shared retry policy; RabbitMQ dead-letters rejected Celery messages."""

from celery import Task
from celery.exceptions import Ignore, Reject, Retry
from loguru import logger

from infrastructure.core.settings import get_messaging_settings


class ReliableTask(Task):
    abstract = True

    def __call__(self, *args, **kwargs):
        # Celery already installed the delivery request. Calling Task.__call__
        # here would replace it and lose the retry count and routing information.
        try:
            return self.run(*args, **kwargs)
        except (Ignore, Reject, Retry):
            raise
        except (ValueError, TypeError) as exc:
            logger.error("Invalid task '{}' [{}]: {}", self.name, self.request.id, exc)
            raise Reject(str(exc), requeue=False) from exc
        except Exception as exc:
            settings = get_messaging_settings()
            if self.request.retries >= settings.rabbitmq_max_retry_attempts:
                logger.error("Task '{}' [{}] exhausted retries: {}", self.name, self.request.id, exc)
                raise Reject(str(exc), requeue=False) from exc
            logger.warning(
                "Retrying task '{}' [{}], attempt {}/{}: {}",
                self.name, self.request.id, self.request.retries + 1,
                settings.rabbitmq_max_retry_attempts, exc,
            )
            try:
                raise self.retry(
                    exc=exc,
                    countdown=settings.rabbitmq_retry_delay_ms / 1000,
                    max_retries=settings.rabbitmq_max_retry_attempts,
                    mandatory=True,
                )
            except Reject as publish_error:
                # Celery rejects if publishing the retry fails. Keep the
                # original delivery so a broker outage cannot discard work.
                logger.error("Retry publication failed for '{}' [{}]; requeueing: {}",
                             self.name, self.request.id, publish_error)
                raise Reject(str(publish_error), requeue=True) from publish_error
