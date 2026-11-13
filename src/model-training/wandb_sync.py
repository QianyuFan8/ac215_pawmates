"""`wandb sync`, with the crash that stops every upload patched out.

    uv run python wandb_sync.py --entity ENTITY --project PROJECT wandb/offline-run-*

Why this exists. `api.wandb.ai` answers

    query { ServerSettingsType: __type(name: "ServerSettings") { fields { name } } }

with `{"ServerSettingsType": null}` -- the type is gone from the schema. Every wandb version then runs, in
`Api.server_settings_introspection`:

    res.get("ServerSettingsType", {}).get("fields", [{}])

`res` is `{"ServerSettingsType": None}`, which is truthy, so the `if res else []` fallback underneath does
not fire; `.get("fields")` is called on None and raises. The call sits inside `upsert_run`, so **it breaks
creating a run at all** -- offline sync and a live `wandb.init()` alike. Confirmed identical in 0.18.7 (the
version that wrote our runs) and 0.24.2 (current at the time of writing).

The sync then prints `... done.` and writes a `.synced` marker anyway, so a failed upload looks exactly
like a successful one. The only way to tell is to ask the server whether the run is there:

    python -c "import wandb; print([p.name for p in wandb.Api().projects('<entity>')])"

Setting `_server_settings_type` to `[]` is what that `if res else []` fallback was already trying to do:
treat the server as advertising no settings. Nothing else is changed.

Remove this file once wandb guards the null -- check whether `res.get("ServerSettingsType", {})` in
`wandb/sdk/internal/internal_api.py` has grown an `or {}`.
"""
import sys

import wandb.sdk.internal.internal_api as internal_api


def _server_settings_introspection(self) -> None:
    """No-op stand-in: the server no longer exposes the type this probed for."""
    if self._server_settings_type is None:
        self._server_settings_type = []


def main() -> int:
    internal_api.Api.server_settings_introspection = _server_settings_introspection
    from wandb.cli.cli import cli
    argv = sys.argv[1:]
    if not argv or argv[0] != "sync":
        argv = ["sync", *argv]
    cli(argv)        # click calls sys.exit itself
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
