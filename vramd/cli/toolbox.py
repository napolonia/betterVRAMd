"""Toolbox CLI commands."""
from __future__ import annotations

import argparse
from pathlib import Path

from vramd.plugins.package_builder import build_package


def register_commands(subparsers) -> None:
    toolbox = subparsers.add_parser(
        "toolbox",
        help="Build and inspect Toolbox packages.",
    )
    commands = toolbox.add_subparsers(dest="toolbox_command")

    package = commands.add_parser(
        "package",
        help="Build a validated .bvrplugin from a package source directory.",
        description=(
            "Package a directory containing manifest.json and its declared payload files. "
            "The command validates the finished archive using the same inspection contract "
            "used by Toolbox installation; it never executes package code or setup hooks."
        ),
        epilog=(
            "Example:\n"
            "  vramd toolbox package ./packages/web-search --output ./dist/web-search.bvrplugin\n"
            "  vramd toolbox package ./packages/web-search --output ./dist/web-search.bvrplugin --force\n"
            "Integration wheel SHA-256 digests may be omitted from source manifest wheel records; "
            "the builder calculates them from the included wheel files."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    package.add_argument(
        "source",
        type=Path,
        metavar="SOURCE_DIR",
        help="Package source directory containing a root manifest.json.",
    )
    package.add_argument(
        "--output",
        "-o",
        type=Path,
        required=True,
        metavar="FILE",
        help="Destination .bvrplugin file; its parent directory must already exist.",
    )
    package.add_argument(
        "--force",
        action="store_true",
        help="Replace an existing output package.",
    )
    package.set_defaults(handler=handle_package, requires_manager=False)


def handle_package(args: argparse.Namespace) -> int:
    result = build_package(
        args.source,
        args.output,
        overwrite=getattr(args, "force", False),
    )
    print(
        f"Built {result.path}\n"
        f"  Plugin: {result.plugin_id}\n"
        f"  Version: {result.version}\n"
        f"  Files: {result.file_count}\n"
        f"  Archive: {result.archive_size} bytes"
    )
    return 0
