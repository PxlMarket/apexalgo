#!/usr/bin/env python3
"""
Manager: runs every enabled strategy config as its own Runner in its own thread.

Discovery: scans a configs/ folder. Every *.json with "enabled": true gets a
runner. Files with "enabled": false, or removed, get stopped on the next scan.

  python3 manager.py                 # uses /root/apexalgo/configs
  python3 manager.py /path/to/configs

Drop a config in the folder -> it starts. Set enabled false or delete it -> it
stops. This is the whole "production line": one process, config-driven.
"""
import os
import sys
import json
import time
import logging
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "strategies"))

import strategy as strat_mod
import runner as runner_mod

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s | %(name)s | %(levelname)s | %(message)s")
logging.getLogger("oandapyV20").setLevel(logging.WARNING)
log = logging.getLogger("manager")

SCAN_SECONDS = 15


def load_strategy_module(strategy_type):
    """Import strategies/<type>.py so it registers itself."""
    path = os.path.join(HERE, "strategies", f"{strategy_type}.py")
    if not os.path.exists(path):
        raise FileNotFoundError(f"No strategy file for type '{strategy_type}' "
                                f"(expected strategies/{strategy_type}.py)")
    import importlib
    importlib.import_module(f"strategies.{strategy_type}")


class ManagedRunner:
    def __init__(self, config, mtime):
        self.name = config["name"]
        self.config = config
        self.mtime = mtime
        self.runner = None
        self.thread = None

    def start(self):
        load_strategy_module(self.config["strategy_type"])
        StratCls = strat_mod.get_strategy(self.config["strategy_type"])
        strat = StratCls(self.config.get("params", {}))
        self.runner = runner_mod.Runner(self.config, strat,
                                        logger=logging.getLogger(self.name))
        self.thread = threading.Thread(target=self.runner.run, daemon=True,
                                       name=self.name)
        self.thread.start()
        log.info(f"Started: {self.name}")

    def stop(self):
        if self.runner:
            self.runner.stop()
        log.info(f"Stopping: {self.name} (will exit after its current poll)")


class Manager:
    def __init__(self, configs_dir):
        self.configs_dir = configs_dir
        self.active = {}   # name -> ManagedRunner
        os.makedirs(configs_dir, exist_ok=True)

    def _read_configs(self):
        """Return {name: (config, mtime)} for every enabled json in the folder."""
        out = {}
        for fn in os.listdir(self.configs_dir):
            if not fn.endswith(".json"):
                continue
            path = os.path.join(self.configs_dir, fn)
            try:
                cfg = json.load(open(path))
            except Exception as e:
                log.error(f"Bad config {fn}: {e}")
                continue
            if not cfg.get("enabled", False):
                continue
            name = cfg.get("name")
            if not name:
                log.error(f"Config {fn} has no 'name', skipping")
                continue
            out[name] = (cfg, os.path.getmtime(path))
        return out

    def scan(self):
        desired = self._read_configs()

        # stop runners that are gone or disabled
        for name in list(self.active):
            if name not in desired:
                self.active[name].stop()
                del self.active[name]

        # start new, restart changed
        for name, (cfg, mtime) in desired.items():
            if name not in self.active:
                mr = ManagedRunner(cfg, mtime)
                try:
                    mr.start()
                    self.active[name] = mr
                except Exception as e:
                    log.error(f"Failed to start {name}: {e}")
            elif mtime > self.active[name].mtime:
                # config edited -> restart it to pick up changes
                log.info(f"Config changed: {name}, restarting")
                self.active[name].stop()
                del self.active[name]
                mr = ManagedRunner(cfg, mtime)
                try:
                    mr.start()
                    self.active[name] = mr
                except Exception as e:
                    log.error(f"Failed to restart {name}: {e}")

    def run(self):
        log.info(f"Manager watching {self.configs_dir} (scan every {SCAN_SECONDS}s)")
        while True:
            try:
                self.scan()
            except Exception as e:
                log.error(f"Scan error: {e}")
            time.sleep(SCAN_SECONDS)


if __name__ == "__main__":
    configs_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "configs")
    Manager(configs_dir).run()
