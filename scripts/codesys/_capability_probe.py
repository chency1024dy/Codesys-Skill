def safe_get(obj, name, default=None):
    try:
        return getattr(obj, name)
    except Exception:
        return default


def safe_call(obj, name, default=None):
    try:
        method = getattr(obj, name)
    except Exception:
        return default
    try:
        return method()
    except Exception:
        return default


def has_attr(obj, name):
    try:
        getattr(obj, name)
        return True
    except Exception:
        return False


def is_callable(value):
    return hasattr(value, "__call__")


def first_supported_method(obj, names):
    for name in names:
        candidate = safe_get(obj, name)
        if is_callable(candidate):
            return name
    return None


def to_jsonable(value):
    if value is None:
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    try:
        return str(value)
    except Exception:
        return repr(value)


def capability_summary(capability, available, details=None):
    return {
        "kind": "capability_summary",
        "capability": capability,
        "available": bool(available),
        "details": to_jsonable(details) if details is not None else {},
    }
