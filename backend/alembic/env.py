from logging.config import fileConfig

from alembic import context

from giftcard.cards.infrastructure.models import CardEventRow, CardRow, DeliveryRow
from giftcard.catalog.models import ProductRow
from giftcard.config import Settings
from giftcard.identity.models import SessionRow, UserRow
from giftcard.loyalty.infrastructure.models import AccountRow, LedgerRow
from giftcard.ordering.infrastructure.models import (
    CartRow,
    CheckoutIntentRow,
    OrderingEventRow,
    OrderRow,
)
from giftcard.payment.infrastructure.models import (
    PaymentEventRow,
    PaymentRow,
    ProviderRow,
)
from giftcard.shared.infrastructure.database import Base, create_database_engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Import each context's persistence models here as they are introduced.
assert UserRow.metadata is Base.metadata and SessionRow.metadata is Base.metadata
assert ProductRow.metadata is Base.metadata
assert CartRow.metadata is OrderRow.metadata is Base.metadata
assert OrderingEventRow.metadata is Base.metadata
assert PaymentRow.metadata is PaymentEventRow.metadata is ProviderRow.metadata
assert PaymentRow.metadata is Base.metadata
assert CardRow.metadata is CardEventRow.metadata is DeliveryRow.metadata
assert CardRow.metadata is Base.metadata
assert AccountRow.metadata is LedgerRow.metadata is Base.metadata
assert CheckoutIntentRow.metadata is Base.metadata
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=Settings().resolved_database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_database_engine(Settings())
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
