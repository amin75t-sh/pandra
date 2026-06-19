#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Settings via environment (pydantic-settings). Reads the project .env too."""
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # storage
    DATABASE_URL: str = "sqlite:///./output/roadmaps.db"

    # roadmap LLM
    ROADMAP_LLM_PROVIDER: str = "openai_compatible"
    ROADMAP_LLM_MODEL: str = "default"
    ROADMAP_LLM_TEMPERATURE: float = 0.2
    ROADMAP_LLM_TIMEOUT_SECONDS: int = 60

    # retrieval
    ROADMAP_RAG_TOP_K: int = 8
    ROADMAP_RAG_MAX_TOP_K: int = 20
    ROADMAP_STORE_RAG_TEXT_SNAPSHOT: bool = False
    ROADMAP_ENABLE_RERANKER: bool = True
    ROADMAP_ENABLE_BM25: bool = False

settings = Settings()
