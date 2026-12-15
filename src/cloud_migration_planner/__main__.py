"""Allow ``python -m cloud_migration_planner``."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
