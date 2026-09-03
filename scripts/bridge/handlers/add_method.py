# -*- coding: utf-8 -*-
"""Add an empty ST method below a program or function block."""


def to_text(value):
    if value is None:
        return None
    try:
        return unicode(value)
    except Exception:
        return str(value)


def object_name(obj):
    try:
        return to_text(obj.get_name(False))
    except Exception:
        return to_text(obj)


def find_method_containers(root, target_name):
    matches = []

    def visit(obj, path_parts):
        name = object_name(obj)
        current_path = path_parts + [name]
        if name == target_name:
            try:
                getattr(obj, "create_method")
                matches.append((obj, current_path))
            except Exception:
                pass
        try:
            children = list(obj.get_children(False))
        except Exception:
            children = []
        for child in children:
            visit(child, current_path)

    visit(root, [])
    return matches


def run(project, args):
    parent_name = to_text(args.get("parentName") or "Main_PRG")
    method_name = to_text(args.get("methodName") or "M_Test")
    save_project = bool(args.get("save", True))
    if not parent_name or not method_name:
        raise ValueError("parentName and methodName must not be empty")

    application = project.active_application
    if application is None:
        raise ValueError("The current project has no active application")
    matches = find_method_containers(application, parent_name)
    if not matches:
        raise ValueError(
            "No method-capable POU named %s exists in the active application"
            % parent_name
        )
    if len(matches) > 1:
        raise ValueError(
            "More than one method-capable POU named %s exists: %s"
            % (
                parent_name,
                ", ".join(".".join(path) for _, path in matches),
            )
        )

    parent, parent_path = matches[0]
    existing = [
        child
        for child in list(parent.get_children(False))
        if object_name(child) == method_name
    ]
    dirty_before = bool(project.dirty)
    if existing:
        method = existing[0]
        created = False
    else:
        method = parent.create_method(method_name)
        created = True
    if save_project and project.dirty:
        project.save()
    return {
        "projectPath": to_text(project.path),
        "activeApplication": object_name(application),
        "parentName": parent_name,
        "parentPath": ".".join(parent_path),
        "methodName": object_name(method),
        "methodType": to_text(method.type),
        "created": created,
        "saved": save_project,
        "projectDirtyBefore": dirty_before,
        "projectDirtyAfter": bool(project.dirty),
    }
