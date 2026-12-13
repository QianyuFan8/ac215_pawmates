"""Pulumi entry point: `pulumi up` in this folder runs it (DEPLOY_K8S.md). Everything is in infra.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # Pulumi does not put the program folder on the path

import infra  # noqa: E402

infra.deploy(infra.settings_from_config())
