import itertools

from baselayer.app.env import load_env

_, cfg = load_env()
_next_worker = itertools.count()


def get_app_base_url():
    default_port = 443 if cfg["server.ssl"] else 80
    port = (
        f":{cfg['server.port']}"
        if cfg["server.port"] not in (None, default_port)
        else ""
    )
    return f"{'https' if cfg['server.ssl'] else 'http'}://{cfg['server.host']}{port}"


def app_worker_urls(path):
    """`path` on each app worker, past nginx's rate limit and 60s cutoff."""
    count = cfg["server.processes"]
    first = next(_next_worker)
    return [
        f"http://localhost:{cfg['ports.app_internal'] + (first + i) % count}{path}"
        for i in range(count)
    ]
