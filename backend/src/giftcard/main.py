import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from giftcard.cards.application.service import CardService
from giftcard.cards.infrastructure.delivery import SimulatedEmailDelivery
from giftcard.cards.presentation.routes import router as cards_router
from giftcard.catalog.routes import router as catalog_router
from giftcard.catalog.service import CatalogService
from giftcard.config import Settings
from giftcard.identity.routes import router as identity_router
from giftcard.identity.service import IdentityService
from giftcard.integration.workflow import Workflow
from giftcard.integration.workflow import run_worker as workflow_worker
from giftcard.loyalty.application.service import LoyaltyService
from giftcard.loyalty.presentation.routes import router as loyalty_router
from giftcard.ordering.application.service import OrderingService
from giftcard.ordering.presentation.routes import router as ordering_router
from giftcard.payment.application.service import PaymentService
from giftcard.payment.infrastructure.gateway import SimulatedGateway
from giftcard.payment.presentation.routes import router as payment_router
from giftcard.shared.domain.clock import Clock, SystemClock
from giftcard.shared.infrastructure.database import (
    create_database_engine,
    create_session_factory,
)


def create_app(
    settings: Settings | None = None,
    clock: Clock | None = None,
    *,
    run_worker: bool = False,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = create_database_engine(settings or Settings())
        try:
            factory = create_session_factory(engine)
            active_clock = clock or SystemClock()
            application.state.identity = IdentityService(factory, active_clock)
            catalog = CatalogService(factory)
            loyalty = LoyaltyService(factory, active_clock)
            ordering = OrderingService(factory, catalog, active_clock, loyalty)
            payment = PaymentService(factory, SimulatedGateway(factory), active_clock)
            cards = CardService(
                factory, SimulatedEmailDelivery(factory, active_clock), active_clock
            )
            workflow = Workflow(
                factory, ordering, payment, cards, loyalty, active_clock
            )
            application.state.catalog = catalog
            application.state.ordering = ordering
            application.state.payment = payment
            application.state.cards = cards
            application.state.loyalty = loyalty
            application.state.workflow = workflow
            stop = asyncio.Event()
            task = (
                asyncio.create_task(workflow_worker(workflow, stop))
                if run_worker
                else None
            )
            try:
                yield
            finally:
                stop.set()
                if task is not None:
                    await task
        finally:
            engine.dispose()

    application = FastAPI(title="GiftCard API", version="0.1.0", lifespan=lifespan)

    @application.exception_handler(RequestValidationError)
    async def validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Do not echo request bodies or rejected password values to clients.
        detail = [
            {"loc": error["loc"], "type": error["type"], "msg": error["msg"]}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": detail})

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    application.include_router(identity_router)
    application.include_router(catalog_router)
    application.include_router(ordering_router)
    application.include_router(payment_router)
    application.include_router(cards_router)
    application.include_router(loyalty_router)
    return application


app = create_app(run_worker=True)
