_CACHE: dict[str, object] = {}


def get(key: str):
    return _CACHE.get(key)


def set(key: str, value: object) -> None:
    _CACHE[key] = value


def invalidate(key: str | None = None) -> None:
    if key is None:
        _CACHE.clear()
    else:
        _CACHE.pop(key, None)
