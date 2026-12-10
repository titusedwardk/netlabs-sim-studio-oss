"""PyInstaller GUI entry point."""
from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    """Handle build diagnostics before importing Qt or the real card service."""
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--self-test", action="store_true")
    modes.add_argument("--version", action="store_true")
    args, remaining = parser.parse_known_args(sys.argv[1:] if argv is None else argv)
    if args.self_test or args.version:
        if remaining:
            parser.error("unrecognized arguments: " + " ".join(remaining))
        if args.version:
            from netlabs_sim_studio import __version__

            print(f"netLabs!UG SIM Studio {__version__}")
            return 0
        from netlabs_sim_studio.selftest import run

        return run()

    from netlabs_sim_studio.gui.app import main as gui_main

    return gui_main(remaining)

if __name__ == "__main__":
    raise SystemExit(main())
