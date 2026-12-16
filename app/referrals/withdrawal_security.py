from __future__ import annotations

import hashlib
import hmac
import re
import secrets


PASSWORD_SCRYPT_N = 1 << 14
PASSWORD_SCRYPT_R = 8
PASSWORD_SCRYPT_P = 1
PASSWORD_HASH_BYTES = 32


def normalize_cbe_account_number(value: str) -> str:
    account = re.sub(r"[\s-]", "", str(value or ""))
    if not re.fullmatch(r"[0-9]{8,20}", account):
        raise ValueError("Enter a valid CBE account number using 8–20 digits.")
    return account


def validate_account_holder(value: str) -> str:
    name = " ".join(str(value or "").strip().split())
    if not 2 <= len(name) <= 120 or any(char.isdigit() for char in name):
        raise ValueError("Enter the bank account holder's name (2–120 letters and spaces).")
    return name


def validate_withdrawal_password(value: str) -> str:
    password = str(value or "")
    if not 10 <= len(password) <= 128:
        raise ValueError("Choose a withdrawal password from 10 to 128 characters.")
    if not any(char.isalpha() for char in password) or not any(char.isdigit() for char in password):
        raise ValueError("Use at least one letter and one number in the withdrawal password.")
    return password


def hash_withdrawal_password(password: str) -> tuple[str, str]:
    password = validate_withdrawal_password(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=PASSWORD_SCRYPT_N,
        r=PASSWORD_SCRYPT_R,
        p=PASSWORD_SCRYPT_P,
        dklen=PASSWORD_HASH_BYTES,
        maxmem=64 * 1024 * 1024,
    )
    return salt.hex(), digest.hex()


def verify_withdrawal_password(password: str, salt_hex: str, digest_hex: str) -> bool:
    if not password or not salt_hex or not digest_hex:
        return False
    try:
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        if len(salt) != 16 or len(expected) != PASSWORD_HASH_BYTES:
            return False
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=PASSWORD_SCRYPT_N,
            r=PASSWORD_SCRYPT_R,
            p=PASSWORD_SCRYPT_P,
            dklen=PASSWORD_HASH_BYTES,
            maxmem=64 * 1024 * 1024,
        )
    except (ValueError, UnicodeEncodeError):
        return False
    return hmac.compare_digest(actual, expected)
