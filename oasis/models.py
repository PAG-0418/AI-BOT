from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=1000)
    language: Literal["en", "ro", "ru"] = "en"
    conversation_id: str | None = Field(default=None,pattern=r'^[a-f0-9]{32}$')

    @field_validator("message")
    @classmethod
    def nonblank(cls, value):
        if not value.strip() or any(ord(c) < 32 and c not in "\n\t" for c in value):
            raise ValueError("Invalid message")
        return value.strip()


class Source(BaseModel):
    document_id: str
    title: str
    url: str


class Answer(BaseModel):
    status: Literal["answered", "refused", "unknown"]
    answer: str
    language: Literal["en", "ro", "ru"]
    sources: list[Source]
    knowledge_version: str
    diagnostic: str = Field(default='evidence',exclude=True)


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fact_ids: list[str] = Field(max_length=4)
