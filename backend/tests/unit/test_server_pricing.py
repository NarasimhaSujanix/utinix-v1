"""Conduit's provider and price per alias, built from the real Cortex catalogue (ADR 0033, #579)."""

from __future__ import annotations

from pathlib import Path

from utinix.cortex.catalogue import Price, load_catalogue
from utinix_server.main import pricing_from_catalogue

CATALOGUE = Path(__file__).resolve().parents[3] / "deploy" / "cortex" / "catalogue.yaml"


def test_our_models_are_local_and_claude_is_anthropic() -> None:
    lookup = pricing_from_catalogue(load_catalogue(CATALOGUE))

    reason, claude = lookup("reason"), lookup("claude")

    assert reason is not None
    assert reason.provider == "local"
    assert claude is not None
    assert claude.provider == "anthropic"
    assert lookup("no-such-alias") is None


def test_a_catalogue_price_becomes_the_rows_cost() -> None:
    cat = load_catalogue(CATALOGUE)
    server = cat.aliases["reason"].server
    servers = dict(cat.servers)
    servers[server] = servers[server].model_copy(
        update={"price": Price(input_per_mtok=50.0, output_per_mtok=250.0)}
    )
    lookup = pricing_from_catalogue(cat.model_copy(update={"servers": servers}))

    pricing = lookup("reason")

    assert pricing is not None
    assert pricing.cost_inr(1_000_000, 0) == 50.0
    assert pricing.cost_inr(40, 2) == round((40 * 50.0 + 2 * 250.0) / 1_000_000, 4)


def test_no_price_means_no_cost_not_zero() -> None:
    cat = load_catalogue(CATALOGUE)
    server = cat.aliases["reason"].server
    servers = dict(cat.servers)
    servers[server] = servers[server].model_copy(update={"price": None})
    pricing = pricing_from_catalogue(cat.model_copy(update={"servers": servers}))("reason")

    assert pricing is not None
    assert pricing.cost_inr(40, 2) is None
