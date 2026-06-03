from __future__ import print_function

import platform
import sys


def safe_hasattr(obj, name):
    try:
        getattr(obj, name)
        return True
    except Exception:
        return False


def main():
    print("SCRIPT_OK")
    print("sys.argv: {0}".format(list(sys.argv)))
    print("Python version: {0}".format(sys.version.replace("\n", " ")))
    print("platform.python_implementation: {0}".format(platform.python_implementation()))

    projects_available = "projects" in globals()
    system_available = "system" in globals()

    print("projects available: {0}".format(projects_available))
    print("system available: {0}".format(system_available))

    primary_exists = False
    if projects_available:
        primary_exists = safe_hasattr(projects, "primary")
    print("projects.primary exists: {0}".format(primary_exists))


if __name__ == "__main__":
    main()
