"""Rendered Forge manifests keep the single-Spark rules: memory, isolation, offline, probes."""

from __future__ import annotations

from typing import Any

import pytest

from utinix.cortex.catalogue import Catalogue
from utinix.cortex.manifests import CLIENT_LABEL, main, render, vllm_args

from .conftest import CATALOGUE


def _by_kind(docs: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [d for d in docs if d["kind"] == kind]


def _container(deploy: dict[str, Any]) -> dict[str, Any]:
    (c,) = deploy["spec"]["template"]["spec"]["containers"]
    return c


def test_one_deployment_and_service_per_server(catalogue: Catalogue) -> None:
    docs = render(catalogue)
    names = {f"forge-{n}" for n in catalogue.production_servers}
    assert {d["metadata"]["name"] for d in _by_kind(docs, "Deployment")} == names
    assert {d["metadata"]["name"] for d in _by_kind(docs, "Service")} == names


def test_memory_is_guaranteed_and_matches_catalogue(catalogue: Catalogue) -> None:
    for d in _by_kind(render(catalogue), "Deployment"):
        server = catalogue.servers[d["metadata"]["name"].removeprefix("forge-")]
        res = _container(d)["resources"]
        assert res["requests"]["memory"] == res["limits"]["memory"]
        assert res["limits"]["memory"] == f"{server.memory_limit_gib:g}Gi"
        args = _container(d)["args"]
        i = args.index("--gpu-memory-utilization")
        assert float(args[i + 1]) == server.gpu_memory_utilization


def test_rollouts_never_run_two_copies(catalogue: Catalogue) -> None:
    for d in _by_kind(render(catalogue), "Deployment"):
        assert d["spec"]["strategy"] == {"type": "Recreate"}
        assert d["spec"]["replicas"] == 1
        assert d["spec"]["template"]["spec"]["priorityClassName"] == "forge-critical"


def test_pods_are_offline_pinned_and_do_not_log_prompts(catalogue: Catalogue) -> None:
    for d in _by_kind(render(catalogue), "Deployment"):
        c = _container(d)
        env = {e["name"]: e["value"] for e in c["env"]}
        assert env["HF_HUB_OFFLINE"] == "1"
        assert env["VLLM_NO_USAGE_STATS"] == "1"
        assert "--revision" in c["args"]
        assert "--enable-log-requests" not in c["args"]
        mounts = {m["name"]: m for m in c["volumeMounts"]}
        assert mounts["models"]["readOnly"] is True


def test_pods_meet_restricted_pod_security(catalogue: Catalogue) -> None:
    for d in _by_kind(render(catalogue), "Deployment"):
        spec = d["spec"]["template"]["spec"]
        assert spec["securityContext"]["runAsNonRoot"] is True
        assert spec["automountServiceAccountToken"] is False
        assert all("hostPath" not in v for v in spec["volumes"])
        sc = _container(d)["securityContext"]
        assert sc["allowPrivilegeEscalation"] is False
        assert sc["capabilities"] == {"drop": ["ALL"]}


def test_startup_probe_allows_a_slow_cold_load(catalogue: Catalogue) -> None:
    for d in _by_kind(render(catalogue), "Deployment"):
        p = _container(d)["startupProbe"]
        assert p["periodSeconds"] * p["failureThreshold"] >= 15 * 60
        assert p["httpGet"]["path"] == "/health"


def test_network_policy_admits_only_cortex_clients_and_denies_egress(
    catalogue: Catalogue,
) -> None:
    (np,) = _by_kind(render(catalogue), "NetworkPolicy")
    assert np["spec"]["egress"] == []
    assert set(np["spec"]["policyTypes"]) == {"Ingress", "Egress"}
    (rule,) = np["spec"]["ingress"]
    clients = [p for p in rule["from"] if CLIENT_LABEL in p["podSelector"]["matchLabels"]]
    assert {
        p["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"] for p in clients
    } == {
        "utinix",
        "utinix-staging",
    }
    assert {p["port"] for p in rule["ports"]} == {s.port for s in catalogue.servers.values()}


def test_reranker_args_carry_overrides(catalogue: Catalogue) -> None:
    args = vllm_args("rerank", catalogue.servers["rerank"])
    assert args[args.index("--runner") + 1] == "pooling"
    assert "Qwen3ForSequenceClassification" in args[args.index("--hf-overrides") + 1]


def test_reason_args_carry_reasoning_parser(catalogue: Catalogue) -> None:
    args = vllm_args("reason", catalogue.servers["reason"])
    assert args[args.index("--reasoning-parser") + 1] == "qwen3"
    assert args[args.index("--served-model-name") + 1] == "reason"


def test_cli_renders(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(CATALOGUE)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Generated from")
    assert out.count("kind: Deployment") == 4  # reason, embed, rerank, guard


def test_kv_cache_is_pinned_in_bytes(catalogue: Catalogue) -> None:
    server = catalogue.servers["reason"]
    assert server.kv_cache_gib is not None
    args = vllm_args("reason", server)
    assert int(args[args.index("--kv-cache-memory-bytes") + 1]) == int(server.kv_cache_gib * 2**30)


def test_json_mode_forbids_free_whitespace(catalogue: Catalogue) -> None:
    args = vllm_args("reason", catalogue.servers["reason"])
    i = args.index("--structured-outputs-config")
    assert '"disable_any_whitespace":true' in args[i + 1]


def test_candidates_are_never_rendered(catalogue: Catalogue) -> None:
    names = {d["metadata"]["name"] for d in render(catalogue) if d["kind"] == "Deployment"}
    assert not any(n.endswith(("gemma-e2b", "gemma-e4b", "granite-h-1b")) for n in names)
    assert len(names) == len(catalogue.production_servers)
