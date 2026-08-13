import secrets


def new_public_id(prefix: str) -> str:
    if not prefix.isalpha() or not prefix.islower():
        raise ValueError("ID prefix must contain lowercase letters only")
    return f"{prefix}_{secrets.token_urlsafe(16)}"
