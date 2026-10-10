"""Password login for the admin console."""
import hashlib
import hmac
from dataclasses import dataclass


@dataclass
class User:
    name: str
    salt: bytes
    password_hash: bytes


def hash_password(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)


class Auth:
    def __init__(self, users: dict[str, User]):
        self.users = users

    def login(self, name: str, password: str) -> bool:
        user = self.users.get(name)
        if user is None:
            return False
        return hmac.compare_digest(hash_password(password, user.salt), user.password_hash)
