"""The model catalogue: one YAML file that is both Cortex's config and the Forge chart's values.

``deploy/cortex/catalogue.yaml`` names every model server (model, pinned revision, licence, memory
share, engine flags) and every alias (which server, which generation settings, which deadlines).
Loading it validates the shape and the memory budget; an invalid catalogue never reaches traffic.

``external`` lists chat models that are not ours (ADR 0030): reached only through the LiteLLM
proxy, never started here, and outside the memory budget, the manifests and the health checks.
"""

from __future__ import annotations

import os
import re
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from utinix.cortex.errors import CatalogueError
from utinix.cortex.ports import ChatAlias

_NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
REQUIRED_ALIASES = frozenset({"reason", "draft", "swift", "embed", "rerank"})
# Headroom a vLLM process needs on the host side beyond its GPU fraction (Python, CUDA context).
PROCESS_OVERHEAD_GIB = 2.0


class ServerKind(StrEnum):
    CHAT = "chat"
    EMBED = "embed"
    RERANK = "rerank"


class Provider(StrEnum):
    """Who serves an external model. Every value means: the prompt leaves the premises."""

    ANTHROPIC = "anthropic"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Engine(_Strict):
    image: str
    tag: str
    digest: str = ""  # sha256:..., set when the release is frozen

    @property
    def reference(self) -> str:
        return f"{self.image}@{self.digest}" if self.digest else f"{self.image}:{self.tag}"


class Tenant(_Strict):
    """Memory on the box that is not ours but counts against the same budget."""

    gib: float = Field(ge=0)
    gpu_fraction: float = Field(default=0.0, ge=0, le=1)
    owner: str


class Budget(_Strict):
    gpu_total_gib: float = Field(gt=0)  # what --gpu-memory-utilization is a fraction of
    usable_gib: float = Field(gt=0)  # what the OS can hand out
    floor_gib: float = Field(ge=0)  # MemAvailable never goes below this
    max_fraction_sum: float = Field(gt=0, le=1)
    tenants: dict[str, Tenant] = Field(default_factory=dict[str, Tenant])


class Price(_Strict):
    """What one million tokens cost, in rupees (ADR 0033).

    For our own models it is an internal price the lead sets, so a department sees a cost for
    them too; for an outside model it is the provider's price. The LiteLLM proxy meters spend
    with it, and its monthly budgets are in the same unit.
    """

    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)


class Server(_Strict):
    kind: ServerKind
    model: str
    revision: str
    licence: str
    port: int = Field(ge=1024, le=65535)
    gpu_memory_utilization: float = Field(gt=0, le=1)
    memory_limit_gib: float = Field(gt=0)
    max_model_len: int = Field(gt=0)
    max_num_seqs: int = Field(gt=0, le=256)
    # Explicit KV cache size. On unified memory vLLM infers it from the drop in free memory
    # during load, which page-cache release distorts (measured: 24.6 GiB instead of ~11).
    kv_cache_gib: float | None = Field(default=None, gt=0)
    reasoning_parser: str | None = None
    hf_overrides: dict[str, Any] | None = None
    args: list[str] = Field(default_factory=list[str])
    # Evaluation only: no alias may point at it, forge-up and the manifests skip it, and it is
    # outside the production budget. run-local.sh starts it by name, only if memory allows.
    candidate: bool = False
    price: Price | None = None

    @field_validator("revision")
    @classmethod
    def _pinned(cls, v: str) -> str:
        if not _SHA.fullmatch(v):
            raise ValueError("revision must be a full 40-character commit hash, never a branch")
        return v


_ALLOWED_EXTERNAL: dict[Provider, str] = {Provider.ANTHROPIC: "claude-haiku-"}


class External(_Strict):
    """A chat model served by an outside provider through the LiteLLM proxy (ADR 0030).

    It has no port, memory share or revision: nothing of it runs on the box. Cortex reaches it
    only at ``UTINIX_CORTEX_URL_<NAME>``, which the gateway-engine switch points at the proxy;
    without that override there is no address, so the alias cannot be called by accident.
    """

    kind: Literal[ServerKind.CHAT] = ServerKind.CHAT
    provider: Provider
    model: str = Field(min_length=1)  # the provider's own id, e.g. claude-haiku-5-5
    max_model_len: int = Field(gt=0)
    price: Price | None = None

    @model_validator(mode="after")
    def _only_the_allowed_tier(self) -> External:
        # Lead's rule (28 Dec 2026): whatever a user picks, the only outside model we call is
        # Claude Haiku. A larger model is a code change with an ADR, never a config edit.
        prefix = _ALLOWED_EXTERNAL[self.provider]
        if not self.model.startswith(prefix):
            raise ValueError(f"external model {self.model!r} is not allowed: only {prefix}* is")
        return self


class Alias(_Strict):
    server: str
    # generation (chat aliases)
    max_tokens: int | None = Field(default=None, gt=0)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, gt=0, le=1)
    thinking: bool = False
    # Hidden thinking counts against max_tokens; without a cap a long think cuts the answer.
    thinking_budget: int | None = Field(default=None, gt=0)
    # embedding
    query_instruction: str | None = None
    # The vector size the index stores; a reply of any other size is refused.
    dimensions: int | None = Field(default=None, gt=0)
    # reranking
    rerank_format: Literal["plain", "qwen3"] = "plain"
    rerank_instruction: str | None = None
    # deadlines
    first_token_timeout_s: float = Field(default=15.0, gt=0)
    total_timeout_s: float = Field(default=60.0, gt=0)

    @model_validator(mode="after")
    def _budget_leaves_room(self) -> Self:
        if self.thinking and self.thinking_budget is None:
            raise ValueError("a thinking alias must set thinking_budget")
        budget, limit = self.thinking_budget, self.max_tokens
        if budget is not None and limit is not None and budget >= limit:
            raise ValueError("thinking_budget must leave room for the answer in max_tokens")
        return self


class Catalogue(_Strict):
    version: Literal[1]
    service_url_template: str
    engine: Engine
    budget: Budget
    servers: dict[str, Server]
    external: dict[str, External] = Field(default_factory=dict[str, External])
    aliases: dict[str, Alias]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        self._check_names()
        missing = REQUIRED_ALIASES - self.aliases.keys()
        if missing:
            raise ValueError(f"missing aliases: {sorted(missing)}")
        chat_names = {a.value for a in ChatAlias}
        for name, alias in self.aliases.items():
            external = self.external.get(alias.server)
            if external is not None:
                self._check_external_alias(name, alias)
                continue
            server = self.servers.get(alias.server)
            if server is None:
                raise ValueError(f"alias {name!r} points at unknown server {alias.server!r}")
            expected = (
                ServerKind.CHAT
                if name in chat_names
                else ServerKind(name)
                if name in {"embed", "rerank"}
                else None
            )
            if expected is not None and server.kind is not expected:
                raise ValueError(f"alias {name!r} needs a {expected} server, got {server.kind}")
            chat_alias = server.kind is ServerKind.CHAT
            if chat_alias and alias.first_token_timeout_s > alias.total_timeout_s:
                raise ValueError(f"alias {name!r}: first_token_timeout_s exceeds total_timeout_s")
            if server.candidate:
                raise ValueError(f"alias {name!r} points at candidate server {alias.server!r}")
            if alias.thinking and not server.reasoning_parser:
                # Without a parser, hidden reasoning streams as visible content to the user.
                raise ValueError(f"thinking alias {name!r} needs reasoning_parser on its server")
        for name, server in self.servers.items():
            # Decoder servers (chat, and the Qwen3 reranker) need an explicit KV size: vLLM
            # mis-measures free memory on unified-memory machines (ADR 0004).
            decoder = server.kind in (ServerKind.CHAT, ServerKind.RERANK)
            if decoder and server.kv_cache_gib is None:
                raise ValueError(f"{server.kind} server {name!r} must set kv_cache_gib")
        ports = [s.port for s in self.servers.values()]
        if len(ports) != len(set(ports)):
            raise ValueError("two servers share a port")
        return self

    def _check_names(self) -> None:
        for name in (*self.servers, *self.external):
            if not _NAME.fullmatch(name):
                raise ValueError(f"server name {name!r} must be lowercase, digits or '-'")
        clash = self.servers.keys() & self.external.keys()
        if clash:
            raise ValueError(f"{sorted(clash)} named both as a server and as an external model")

    @staticmethod
    def _check_external_alias(name: str, alias: Alias) -> None:
        if name in REQUIRED_ALIASES or name == ChatAlias.GUARD:
            # Answers, retrieval and the safety check must never depend on an outside provider.
            raise ValueError(f"alias {name!r} must be served on the box, not by an external model")
        if alias.thinking:
            # The hidden-thinking fields are vLLM's; an external model gets none of them.
            raise ValueError(f"alias {name!r} on an external model cannot think")
        if alias.max_tokens is None:
            raise ValueError(f"alias {name!r} on an external model must set max_tokens")
        if alias.first_token_timeout_s > alias.total_timeout_s:
            raise ValueError(f"alias {name!r}: first_token_timeout_s exceeds total_timeout_s")

    def is_external(self, name: str) -> bool:
        """True when ``name`` is an outside provider's model: its prompts leave the premises."""
        return name in self.external

    @property
    def production_servers(self) -> dict[str, Server]:
        """Servers that run in production: everything except evaluation candidates."""
        return {n: s for n, s in self.servers.items() if not s.candidate}

    def server_for(self, alias: str) -> tuple[str, Server | External, Alias]:
        a = self.aliases.get(alias)
        if a is None:
            raise CatalogueError(f"unknown alias {alias!r}")
        return a.server, self.external.get(a.server) or self.servers[a.server], a

    def base_url(self, server_name: str) -> str:
        """``UTINIX_CORTEX_URL_<NAME>`` overrides the in-cluster address (local runs, tests).

        An external model has no in-cluster address: only the override (the LiteLLM proxy) reaches
        it, and without one this refuses rather than guess.
        """
        override = os.environ.get(f"UTINIX_CORTEX_URL_{server_name.upper().replace('-', '_')}")
        if override:
            return override.rstrip("/")
        if server_name in self.external:
            msg = f"external model {server_name!r} is reached only through the LiteLLM proxy"
            raise CatalogueError(msg)
        server = self.servers[server_name]
        return self.service_url_template.format(name=server_name, port=server.port).rstrip("/")


class BudgetReport(_Strict):
    fraction_sum: float
    committed_gib: float
    free_gib: float
    problems: list[str]

    @property
    def ok(self) -> bool:
        return not self.problems


def check_budget(cat: Catalogue) -> BudgetReport:
    """The deploy gate: refuse any catalogue that could take the box below the memory floor."""
    b = cat.budget
    problems: list[str] = []
    fraction_sum = sum(s.gpu_memory_utilization for s in cat.production_servers.values()) + sum(
        t.gpu_fraction for t in b.tenants.values()
    )
    if fraction_sum > b.max_fraction_sum + 1e-9:
        problems.append(f"vLLM fractions sum to {fraction_sum:.3f} > {b.max_fraction_sum}")
    for name, s in cat.servers.items():  # candidates too: their own limits must still add up
        needed = s.gpu_memory_utilization * b.gpu_total_gib + PROCESS_OVERHEAD_GIB
        if s.memory_limit_gib < needed:
            problems.append(
                f"{name}: memory limit {s.memory_limit_gib} GiB < {needed:.1f} GiB "
                "(fraction x total + process overhead)"
            )
        if (
            s.kv_cache_gib is not None
            and s.kv_cache_gib >= s.gpu_memory_utilization * b.gpu_total_gib
        ):
            problems.append(f"{name}: kv_cache_gib {s.kv_cache_gib} leaves nothing for weights")
    committed = sum(s.memory_limit_gib for s in cat.production_servers.values()) + sum(
        t.gib for t in b.tenants.values()
    )
    free = b.usable_gib - committed
    if free < b.floor_gib:
        problems.append(f"worst-case free memory {free:.1f} GiB < floor {b.floor_gib} GiB")
    return BudgetReport(
        fraction_sum=round(fraction_sum, 4),
        committed_gib=round(committed, 2),
        free_gib=round(free, 2),
        problems=problems,
    )


def load_catalogue(path: str | Path, *, enforce_budget: bool = True) -> Catalogue:
    try:
        raw: object = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        cat = Catalogue.model_validate(raw)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise CatalogueError(f"invalid catalogue {path}: {exc}") from exc
    if enforce_budget:
        report = check_budget(cat)
        if not report.ok:
            raise CatalogueError("memory budget violated: " + "; ".join(report.problems))
    return cat
