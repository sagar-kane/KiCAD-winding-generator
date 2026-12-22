#!/usr/bin/env python3
"""KiCad 10.99+ IPC API plugin entry point for the Spiral Winding Generator.

Launched out-of-process by KiCad's PCB Editor toolbar button (with
KICAD_API_SOCKET and KICAD_API_TOKEN injected into the environment), or run
directly from a terminal for development / `--demo` offline preview.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
from pathlib import Path

# Ensure sibling package is importable regardless of working directory
PLUGIN_ROOT = Path(__file__).resolve().parent
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

sys.path.insert(0, str(PLUGIN_ROOT / "vendor"))

from spiral_generator.kicad_adapter import (  # noqa: E402
    KiCadConnectionError,
    connect_to_kicad,
    create_demo_context,
)


def _configure_logging() -> Path:
    log_path = Path(tempfile.gettempdir()) / "kicad_spiral_winding.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8")],
    )
    return log_path


def _show_fatal_error(title: str, message: str) -> None:
    """Show errors in the same native toolkit, with stderr fallback."""
    print(f"{title}: {message}", file=sys.stderr)
    try:
        import wx
        app = wx.GetApp() or wx.App(False)
        wx.MessageBox(message, title, wx.OK | wx.ICON_ERROR)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="KiCad 10.99+ IPC API Multi-Layer Spiral Winding Generator"
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Launch in offline demo mode without connecting to KiCad.",
    )
    parser.add_argument(
        "--demo-layers",
        type=int,
        default=4,
        help="Number of simulated copper layers in --demo mode (default: 4).",
    )
    parser.add_argument(
        "--socket",
        default=os.environ.get("KICAD_API_SOCKET"),
        help="Optional explicit KiCad IPC socket/pipe path.",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("KICAD_API_TOKEN"),
        help="Optional explicit KiCad IPC session token.",
    )
    args = parser.parse_args(argv)

    log_path = _configure_logging()
    logger = logging.getLogger("entrypoint")
    logger.info("Starting KiCad Spiral Winding Generator (demo=%s)", args.demo)

    if args.demo:
        context = create_demo_context(layer_count=max(1, min(32, args.demo_layers)))
        refresh_cb = None
    else:
        try:
            context = connect_to_kicad(
                socket_path=args.socket,
                kicad_token=args.token,
            )
        except KiCadConnectionError as exc:
            logger.error("KiCad IPC connection failed: %s", exc)
            _show_fatal_error(
                "KiCad Spiral Winding Generator — Connection Error",
                f"{exc}\n\nLog file: {log_path}",
            )
            return 1
        refresh_cb = lambda: connect_to_kicad(  # noqa: E731
            socket_path=args.socket,
            kicad_token=args.token,
        )

    try:
        import wx
        wx_app = wx.App(False)
        from spiral_generator.ui import SpiralGeneratorApp
        dialog = SpiralGeneratorApp(context=context, refresh_callback=refresh_cb)
        try:
            dialog.run()
        finally:
            dialog.Destroy()
    except ImportError as exc:
        logger.exception("GUI toolkit unavailable")
        _show_fatal_error(
            "GUI Dependency Not Available",
            "The plugin requires wxPython and Shapely in its managed Python environment.\n"
            "Check the PCM dependency installation log.\n\n"
            f"Details: {exc}",
        )
        return 1
    except Exception as exc:
        logger.exception("Unhandled error in Spiral Winding Generator")
        _show_fatal_error(
            "Spiral Winding Generator Error",
            f"An unexpected error occurred:\n\n{exc}\n\nLog file: {log_path}",
        )
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
