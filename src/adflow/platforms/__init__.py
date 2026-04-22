from __future__ import annotations

from adflow.platforms.base import AbstractAdapter


def get_adapter(platform: str, **kwargs: object) -> AbstractAdapter:
    """Factory: return the correct adapter for the given platform name."""
    if platform == "meta":
        from adflow.platforms.meta import MetaAdapter

        return MetaAdapter(**kwargs)  # type: ignore[arg-type]

    msg = f"Unsupported platform: {platform!r}"
    raise ValueError(msg)
