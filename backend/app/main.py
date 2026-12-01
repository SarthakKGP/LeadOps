from fastapi import FastAPI

from .api import ApiError, api_error_response


def create_app() -> FastAPI:
    app = FastAPI(title="LeadOps", version="0.1.0")
    app.add_exception_handler(ApiError, api_error_response)

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
