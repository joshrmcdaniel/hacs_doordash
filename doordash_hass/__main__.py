"""Bridge entry point. Secrets and CLI stdout are never logged."""

import argparse
import logging
import signal
from pathlib import Path

from .config import load_app_config, load_config
from .runtime import Runtime


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    parser.add_argument("--app", action="store_true", help="Read HA app options and MQTT service")
    parser.add_argument("--check-config", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        config = load_app_config() if args.app else load_config(args.config.resolve())
        if args.check_config:
            print(f"Configuration valid: {config.base_topic}; auth={config.auth_mode}")
            return
        runtime = Runtime(config)
    except Exception as exc:
        parser.exit(1, f"Configuration/startup failed ({type(exc).__name__}); check local files.\n")
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: runtime.stop.set())
    runtime.run()


if __name__ == "__main__":
    main()
