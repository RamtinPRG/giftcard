from uuid import UUID, uuid4


def new_id() -> UUID:
    """Generate an opaque identifier; contexts own its business meaning."""
    return uuid4()
