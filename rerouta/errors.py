"""Errors that stop startup or a stage on purpose."""


class SeedDataError(Exception):
    """Seed JSON is missing or invalid. The app must not start."""
