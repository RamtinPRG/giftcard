from fastapi import FastAPI

app = FastAPI(
    title="GiftCard API",
    version="0.1.0",
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
