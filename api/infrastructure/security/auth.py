import secrets
from starlette.concurrency import run_in_threadpool
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError
from application.users import Auth as UserService, public_user

hasher = PasswordHasher()
DUMMY_HASH = hasher.hash(secrets.token_urlsafe(32))


class Passwords:
    async def hash(self, password):
        return await run_in_threadpool(hasher.hash, password)

    async def verify(self, encoded, password):
        try:
            await run_in_threadpool(hasher.verify, encoded or DUMMY_HASH, password)
            return True
        except (VerifyMismatchError, InvalidHashError):
            return False


class Auth(UserService):
    def __init__(self, repo, config):
        super().__init__(repo, config, Passwords())
