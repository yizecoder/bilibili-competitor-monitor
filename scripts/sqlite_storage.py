from __future__ import annotations

import argparse
from pathlib import Path

from app.config import PROJECT_ROOT, get_settings
from app.services.sqlite_storage import (
    create_backup,
    database_path_from_url,
    restore_backup,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="B站UP主数据监控SQLite备份与恢复")
    subparsers = parser.add_subparsers(dest="command", required=True)
    backup_parser = subparsers.add_parser("backup")
    backup_parser.add_argument("--destination", type=Path)
    restore_parser = subparsers.add_parser("restore")
    restore_parser.add_argument("--archive", type=Path, required=True)
    restore_parser.add_argument("--safety-destination", type=Path)
    args = parser.parse_args()

    settings = get_settings()
    database = database_path_from_url(settings.database_url, PROJECT_ROOT)
    default_destination = PROJECT_ROOT / "backups"
    try:
        if args.command == "backup":
            archive = create_backup(database, args.destination or default_destination)
            print(f"备份完成：{archive}")
            return

        safety_backup = restore_backup(
            database,
            args.archive,
            args.safety_destination or default_destination,
            service_host=settings.app_host,
            service_port=settings.app_port,
        )
        if safety_backup:
            print(f"恢复前备份：{safety_backup}")
        print(f"数据库恢复完成：{database}")
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"错误：{exc}\n")


if __name__ == "__main__":
    main()
