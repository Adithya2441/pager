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

# Precedence matters when two categories fit: classify by the failure MECHANISM, not by the kind of
# change that introduced it (a release that leaks memory is memory_leak; a credential rotation done
# through config is auth_failure).
ROOT_CAUSE_HINTS = {
    "bad_deploy": "a new version has a code defect that fails requests right after its deploy "
    "(use memory_leak instead if the defect is memory growth)",
    "memory_leak": "memory grows with traffic until the container is OOM-killed or restarts, "
    "repeatedly; often introduced by a release",
    "db_conn_exhaustion": "the database refuses new connections because a client holds too many",
    "bad_config": "a config value (host, flag, limit) points somewhere wrong or is invalid "
    "(use auth_failure instead if the value is a credential or token version)",
    "stuck_workers": "a service is slow on every request with no deploy or config change",
    "auth_failure": "one service rejects another's credentials (HTTP 401), including after a "
    "credential rotation or a token-version config change",
    "service_down": "a service has no running container",
    "capacity": "more traffic than the current replicas can serve",
    "none": "the problem cleared on its own; no action is needed",
}
