import logging


class USILoggerAdapter(logging.LoggerAdapter):
    def process(self, msg, kwargs):
        return f"[usi-scrapers v{self.extra['version']}] {msg}", kwargs

def get_logger(name: str) -> logging.LoggerAdapter:
    from usi_scrapers import __version__  # single source of truth (imported lazily: the package imports this module)
    logger = logging.getLogger(name)
    return USILoggerAdapter(logger, {"version": __version__})
