"""The models that answered an agent session, as its harness reports them (`HarnessResult.served_models`)."""

from pydantic import BaseModel, ConfigDict, Field


class ServedModel(BaseModel):
    """
    One model that answered in a session, with what its calls used; `cost_usd` is None when none of them had a cost.

    `tokens_in` is every prompt token, the cache counts part of it, as in `fact.core.types.Usage`.
    """

    model_config = ConfigDict(frozen=True)

    model: str = Field(min_length=1)
    calls: int = Field(ge=0)
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)
    cache_write_tokens: int = Field(default=0, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)
