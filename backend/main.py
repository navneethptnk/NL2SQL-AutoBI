"""FastAPI application entrypoint for NL2SQL & Automated BI Copilot."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from backend.config import get_settings
from backend.copilot import BICopilot
from backend.dataset_manager import DatasetLifecycleManager
from backend.llm_client import LLMClient, LLMClientError
from backend.models import (
    DatasetStatusResponse,
    ExampleQuestion,
    HealthResponse,
    QueryRequest,
    QueryResponse,
)

EXAMPLE_QUESTIONS: list[ExampleQuestion] = [
    ExampleQuestion(
        id="ex-1",
        title="Top Revenue Categories",
        question="What are the top 10 product categories in English by total GMV (price + freight) for delivered orders?",
        category="Merchandising",
    ),
    ExampleQuestion(
        id="ex-2",
        title="Monthly Revenue Trend",
        question="Show the monthly trend of delivered order count and total GMV across 2017 and 2018.",
        category="Growth",
    ),
    ExampleQuestion(
        id="ex-3",
        title="Delivery Delay vs Reviews",
        question="Compare the average delivery delay in days and late delivery percentage across each review score (1 to 5).",
        category="Logistics & CX",
    ),
    ExampleQuestion(
        id="ex-4",
        title="Payment Method Mix",
        question="What is the distribution of total payment value and order count across payment types?",
        category="Payments",
    ),
    ExampleQuestion(
        id="ex-5",
        title="Top States by AOV",
        question="Which top 8 customer states generate the highest total GMV and what is their Average Order Value?",
        category="Geography",
    ),
]


@lru_cache
def get_dataset_manager() -> DatasetLifecycleManager:
    return DatasetLifecycleManager(settings=get_settings())


@lru_cache
def get_llm_client() -> LLMClient:
    return LLMClient(settings=get_settings())


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="NL2SQL",
        description="Schema-aware Natural Language-to-SQL and Automated BI dashboard API.",
        version="1.1.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        manager = get_dataset_manager()
        llm = get_llm_client()
        counts = manager.db.get_table_counts()
        return HealthResponse(
            status="ok",
            dialect=manager.db.dialect,
            llm_provider=llm.provider,
            model=llm.model_name,
            database_ready=len(counts) > 0,
            dataset_name=manager.dataset_name,
            is_custom_dataset=manager.is_custom_dataset,
            storage_backend=manager.storage_backend,
            table_counts=counts,
        )

    @app.get("/api/examples", response_model=list[ExampleQuestion])
    def list_examples() -> list[ExampleQuestion]:
        manager = get_dataset_manager()
        if manager.retriever.is_curated_olist:
            return EXAMPLE_QUESTIONS
        return [ExampleQuestion(**item) for item in manager.retriever.suggest_example_questions()]

    @app.get("/api/schema")
    def get_schema() -> dict[str, Any]:
        manager = get_dataset_manager()
        return manager.retriever.get_public_registry()

    @app.get("/api/datasets/status", response_model=DatasetStatusResponse)
    def get_dataset_status() -> DatasetStatusResponse:
        manager = get_dataset_manager()
        return DatasetStatusResponse(**manager.get_status())

    @app.post("/api/datasets/upload", response_model=DatasetStatusResponse)
    async def upload_dataset(
        files: list[UploadFile] = File(...),
        dataset_name: str | None = Form(default=None),
    ) -> DatasetStatusResponse:
        manager = get_dataset_manager()
        payloads: list[tuple[str, bytes]] = []
        for f in files:
            content = await f.read()
            payloads.append((f.filename or "dataset.csv", content))

        try:
            status = manager.upload_csvs(files=payloads, dataset_name=dataset_name)
            return DatasetStatusResponse(**status)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Dataset upload failed: {exc}") from exc

    @app.delete("/api/datasets/active", response_model=DatasetStatusResponse)
    def scrap_active_dataset(clear_default: bool = False) -> DatasetStatusResponse:
        manager = get_dataset_manager()
        try:
            status = manager.scrap_active_dataset(clear_default_postgres=clear_default)
            return DatasetStatusResponse(**status)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to scrap dataset: {exc}") from exc

    @app.post("/api/query", response_model=QueryResponse)
    def query_bi(req: QueryRequest) -> QueryResponse:
        manager = get_dataset_manager()
        llm = get_llm_client()
        copilot = BICopilot(
            db=manager.db,
            retriever=manager.retriever,
            llm=llm,
            settings=settings,
        )
        try:
            return copilot.run(question=req.question, max_rows=req.max_rows)
        except LLMClientError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Unexpected copilot error: {exc}") from exc

    return app


app = create_app()
