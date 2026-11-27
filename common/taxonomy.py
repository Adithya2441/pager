"""Shared incident vocabulary. The agent classifies into these; the scenarios' ground truth uses them too."""

ROOT_CAUSES = (
    "bad_deploy",
    "memory_leak",
    "db_conn_exhaustion",
    "bad_config",
    "stuck_workers",
    "auth_failure",
    "service_down",
    "capacity",
    "none",
)

ROOT_CAUSE_HINTS = {
    "bad_deploy": "a new version started failing right after a deploy",
    "memory_leak": "memory grows until the container is OOM-killed and restarts",
    "db_conn_exhaustion": "the database refuses new connections because a client holds too many",
    "bad_config": "a config value points somewhere wrong or is invalid",
    "stuck_workers": "a service is slow on every request with no deploy or config change",
    "auth_failure": "one service rejects another's credentials",
    "service_down": "a service has no running container",
    "capacity": "more traffic than the current replicas can serve",
    "none": "the problem cleared on its own; no action is needed",
}
