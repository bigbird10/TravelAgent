"""Start TravelAgent's single-worker multi-user service."""

from copy import deepcopy
from pathlib import Path


def main():
    from dotenv import load_dotenv
    import uvicorn

    from .config import MultiUserConfig
    from .main import create_multi_user

    load_dotenv(Path.cwd() / ".env", override=False)
    config = MultiUserConfig.from_env()
    log_config = deepcopy(uvicorn.config.LOGGING_CONFIG)
    for name in ('travelagent.http', 'travelagent.telemetry'):
        log_config['loggers'][name] = {'handlers': ['default'], 'level': 'INFO', 'propagate': False}
    uvicorn.run(create_multi_user(config), host=config.listen_host, port=config.listen_port,
                workers=1, proxy_headers=False, lifespan="on", access_log=False, log_config=log_config)


if __name__ == "__main__":
    main()
