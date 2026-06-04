from __future__ import print_function

import json


TARGET_SCAN_METHODS = (
    "scan_devices",
    "scan_network",
    "get_devices",
    "get_targets",
    "get_all_devices",
    "scan",
)

GATEWAY_METHODS = (
    "get_gateways",
    "gateways",
    "get_gateway_drivers",
    "gateway_drivers",
)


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
    if not is_callable(method):
        return method
    try:
        return method()
    except Exception:
        return default


def to_jsonable(value):
    if value is None:
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return dict((str(key), to_jsonable(item)) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    try:
        return str(value)
    except Exception:
        return repr(value)


def is_callable(value):
    return hasattr(value, "__call__")


def emit_json(payload):
    print(json.dumps(payload, sort_keys=True))


def iter_collection(value):
    if value is None:
        return []
    try:
        return list(value)
    except Exception:
        return [value]


def first_value(obj, names):
    for name in names:
        value = safe_get(obj, name)
        if value is not None:
            return value
        value = safe_call(obj, name)
        if value is not None:
            return value
    return None


def callable_method_names(obj, names):
    available = []
    for name in names:
        value = safe_get(obj, name)
        if is_callable(value):
            available.append(name)
    return available


def first_collection_call(obj, names):
    for name in names:
        value = safe_call(obj, name, None)
        if value is not None:
            return name, iter_collection(value)
    return None, []


def target_record(target, index):
    name = first_value(target, ("name", "device_name", "target_name", "get_name"))
    address = first_value(target, ("address", "ip_address", "target_address", "node_name", "id"))
    return {
        "kind": "online_target",
        "index": index,
        "name": to_jsonable(name),
        "address": to_jsonable(address),
        "raw": to_jsonable(target),
    }


def collect_targets(online_obj):
    method_name, raw_targets = first_collection_call(online_obj, TARGET_SCAN_METHODS)
    targets = []
    for index, target in enumerate(raw_targets):
        record = target_record(target, index)
        record["source_method"] = method_name
        targets.append(record)
    return targets


def gateway_summary(online_obj):
    method_name, gateways = first_collection_call(online_obj, GATEWAY_METHODS)
    return {
        "kind": "online_gateway_summary",
        "online_available": online_obj is not None,
        "source_method": method_name,
        "gateway_count": len(gateways),
        "gateway_methods": callable_method_names(online_obj, GATEWAY_METHODS) if online_obj is not None else [],
    }


def scan_summary(online_obj, targets):
    return {
        "kind": "online_scan_summary",
        "online_available": online_obj is not None,
        "target_count": len(targets),
        "scan_methods": callable_method_names(online_obj, TARGET_SCAN_METHODS) if online_obj is not None else [],
    }


def main():
    online_obj = globals().get("online")
    emit_json({"kind": "start", "workflow": "online_scan_targets"})
    emit_json(gateway_summary(online_obj))
    targets = collect_targets(online_obj) if online_obj is not None else []
    for target in targets:
        emit_json(target)
    emit_json(scan_summary(online_obj, targets))
    emit_json({"kind": "end", "workflow": "online_scan_targets", "target_count": len(targets)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
