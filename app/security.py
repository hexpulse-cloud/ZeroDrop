import hashlib
import os
from cryptography.fernet import Fernet
from dotenv import load_dotenv

load_dotenv()

_master_key = os.getenv("FERNET_MASTER_KEY")
if not _master_key:
    raise RuntimeError("FERNET_MASTER_KEY is missing from .env")

_fernet = Fernet(_master_key.encode())


def encrypt_key(plain_key: str) -> str:
    return _fernet.encrypt(plain_key.encode()).decode()


def decrypt_key(encrypted_key: str) -> str:
    return _fernet.decrypt(encrypted_key.encode()).decode()


def hash_key(plain_key: str) -> str:
    return hashlib.sha256(plain_key.encode()).hexdigest()