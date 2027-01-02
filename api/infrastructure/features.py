from sqlalchemy import select
from domain.features import DEFAULT_FEATURES
from infrastructure.db.models import FeatureSetting


async def read_features(session):
    values = dict((await session.execute(select(FeatureSetting.key, FeatureSetting.enabled))).all())
    return {key: values.get(key, default) for key, default in DEFAULT_FEATURES.items()}
