"""Render Forge's Kubernetes manifests from the catalogue: one vLLM pod per server.

``python -m utinix.cortex.manifests deploy/cortex/catalogue.yaml > forge.yaml``

The catalogue is the single source of truth, so the memory a pod may use, the fraction vLLM
claims and the alias Cortex calls can never drift apart. Rendering refuses a catalogue that
breaks the budget. Every choice below exists because the box is one shared-memory Spark:

- ``Recreate``: a rolling update would briefly run two copies of a 39 GiB model.
- requests == limits (Guaranteed QoS): the kubelet evicts model pods last, never first.
- one GPU, shared: pods use the ``nvidia`` runtime class instead of claiming ``nvidia.com/gpu``,
  so the fractions in the catalogue (not the device plugin) divide the GPU.
- offline: weights are pre-staged and pinned; the pod has no egress and never phones home.
- weights arrive through a read-only local PersistentVolume, because Pod Security "restricted"
  forbids hostPath.
- startup probe allows 20 minutes: a cold NVFP4 load plus kernel warm-up takes 10-15.
"""

from __future__ import annotations

import json
import shlex
import sys
from typing import Any

import yaml

from utinix.cortex.catalogue import Catalogue, Server, load_catalogue
from utinix.cortex.errors import CatalogueError

NAMESPACE = "models"
PRIORITY_CLASS = "forge-critical"
MODELS_HOST_PATH = "/var/lib/utinix/models"  # the Hugging Face cache, staged and read-only
MODELS_CLAIM = "forge-models"
CLIENT_NAMESPACES = ("utinix", "utinix-staging")  # production and staging share the servers
CLIENT_LABEL = "utinix.io/cortex-client"  # set only on api and worker pods
METRICS_NAMESPACE = "observability"
PART_OF = "forge"

type Doc = dict[str, Any]


def _labels(name: str) -> dict[str, str]:
    return {
        "app.kubernetes.io/name": f"forge-{name}",
        "app.kubernetes.io/part-of": PART_OF,
        "app.kubernetes.io/managed-by": "utinix-cortex-manifests",
    }


def vllm_args(name: str, server: Server) -> list[str]:
    args = [
        "serve",
        server.model,
        "--revision",
        server.revision,
        "--served-model-name",
        name,
        "--host",
        "0.0.0.0",  # noqa: S104 - inside the pod; the NetworkPolicy decides who connects
        "--port",
        str(server.port),
        "--gpu-memory-utilization",
        f"{server.gpu_memory_utilization}",
        "--max-model-len",
        str(server.max_model_len),
        "--max-num-seqs",
        str(server.max_num_seqs),
        "--disable-uvicorn-access-log",
    ]
    if server.kv_cache_gib is not None:
        args += ["--kv-cache-memory-bytes", str(int(server.kv_cache_gib * 2**30))]
    if server.reasoning_parser:
        args += ["--reasoning-parser", server.reasoning_parser]
    if server.hf_overrides:
        args += ["--hf-overrides", json.dumps(server.hf_overrides, separators=(",", ":"))]
    return args + list(server.args)


def _deployment(cat: Catalogue, name: str, server: Server) -> Doc:
    gib = f"{server.memory_limit_gib:g}Gi"
    probe = {"httpGet": {"path": "/health", "port": "http"}}
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": f"forge-{name}", "namespace": NAMESPACE, "labels": _labels(name)},
        "spec": {
            "replicas": 1,
            "strategy": {"type": "Recreate"},
            "selector": {"matchLabels": {"app.kubernetes.io/name": f"forge-{name}"}},
            "template": {
                "metadata": {
                    "labels": _labels(name),
                    "annotations": {
                        "utinix.io/model": server.model,
                        "utinix.io/revision": server.revision,
                        "utinix.io/licence": server.licence,
                        "utinix.io/gpu-memory-utilization": f"{server.gpu_memory_utilization}",
                    },
                },
                "spec": {
                    "priorityClassName": PRIORITY_CLASS,
                    "runtimeClassName": "nvidia",
                    "automountServiceAccountToken": False,
                    "enableServiceLinks": False,
                    "terminationGracePeriodSeconds": 60,
                    "securityContext": {
                        "runAsNonRoot": True,
                        "runAsUser": 1000,
                        "runAsGroup": 1000,
                        "fsGroup": 1000,
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                    "containers": [
                        {
                            "name": "vllm",
                            "image": cat.engine.reference,
                            "imagePullPolicy": "IfNotPresent",
                            "command": ["vllm"],
                            "args": vllm_args(name, server),
                            "ports": [{"name": "http", "containerPort": server.port}],
                            "env": [
                                {"name": "HF_HOME", "value": "/models"},
                                {"name": "HF_HUB_OFFLINE", "value": "1"},
                                {"name": "TRANSFORMERS_OFFLINE", "value": "1"},
                                {"name": "VLLM_NO_USAGE_STATS", "value": "1"},
                                {"name": "DO_NOT_TRACK", "value": "1"},
                                {"name": "NVIDIA_VISIBLE_DEVICES", "value": "all"},
                                # FlashInfer sampler JIT on GB10 is slow and races vLLM's memory
                                # profiler on unified memory; the plain sampler avoids it.
                                {"name": "VLLM_USE_FLASHINFER_SAMPLER", "value": "0"},
                                {"name": "HOME", "value": "/tmp"},  # noqa: S108 - emptyDir
                            ],
                            "resources": {
                                "requests": {"memory": gib, "cpu": "2"},
                                "limits": {"memory": gib},
                            },
                            "startupProbe": {**probe, "periodSeconds": 10, "failureThreshold": 120},
                            "readinessProbe": {**probe, "periodSeconds": 5, "failureThreshold": 2},
                            "livenessProbe": {
                                **probe,
                                "periodSeconds": 15,
                                "timeoutSeconds": 5,
                                "failureThreshold": 4,
                            },
                            "securityContext": {
                                "allowPrivilegeEscalation": False,
                                "capabilities": {"drop": ["ALL"]},
                            },
                            "volumeMounts": [
                                {"name": "models", "mountPath": "/models", "readOnly": True},
                                {"name": "tmp", "mountPath": "/tmp"},  # noqa: S108 - emptyDir
                                {"name": "shm", "mountPath": "/dev/shm"},  # noqa: S108 - RAM emptyDir
                            ],
                        }
                    ],
                    "volumes": [
                        {
                            "name": "models",
                            "persistentVolumeClaim": {"claimName": MODELS_CLAIM, "readOnly": True},
                        },
                        {"name": "tmp", "emptyDir": {"sizeLimit": "8Gi"}},
                        {"name": "shm", "emptyDir": {"medium": "Memory", "sizeLimit": "1Gi"}},
                    ],
                },
            },
        },
    }


def _service(name: str, server: Server) -> Doc:
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": f"forge-{name}", "namespace": NAMESPACE, "labels": _labels(name)},
        "spec": {
            "type": "ClusterIP",
            "selector": {"app.kubernetes.io/name": f"forge-{name}"},
            "ports": [{"name": "http", "port": server.port, "targetPort": "http"}],
        },
    }


def _model_storage() -> list[Doc]:
    return [
        {
            "apiVersion": "v1",
            "kind": "PersistentVolume",
            "metadata": {"name": MODELS_CLAIM},
            "spec": {
                "capacity": {"storage": "500Gi"},
                "accessModes": ["ReadOnlyMany"],
                "persistentVolumeReclaimPolicy": "Retain",
                "storageClassName": MODELS_CLAIM,
                "claimRef": {"namespace": NAMESPACE, "name": MODELS_CLAIM},
                "local": {"path": MODELS_HOST_PATH},
                "nodeAffinity": {
                    "required": {
                        "nodeSelectorTerms": [
                            {
                                "matchExpressions": [
                                    {
                                        "key": "kubernetes.io/os",
                                        "operator": "In",
                                        "values": ["linux"],
                                    }
                                ]
                            }
                        ]
                    }
                },
            },
        },
        {
            "apiVersion": "v1",
            "kind": "PersistentVolumeClaim",
            "metadata": {"name": MODELS_CLAIM, "namespace": NAMESPACE},
            "spec": {
                "accessModes": ["ReadOnlyMany"],
                "storageClassName": MODELS_CLAIM,
                "volumeName": MODELS_CLAIM,
                "resources": {"requests": {"storage": "500Gi"}},
            },
        },
    ]


def _network_policy(cat: Catalogue) -> Doc:
    """Only Cortex (api and worker pods) may call a model; Prometheus may scrape; no egress."""
    ports = [{"protocol": "TCP", "port": s.port} for s in cat.servers.values()]
    clients = [
        {
            "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": ns}},
            "podSelector": {"matchLabels": {CLIENT_LABEL: "true"}},
        }
        for ns in CLIENT_NAMESPACES
    ]
    scraper = {
        "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": METRICS_NAMESPACE}},
        "podSelector": {"matchLabels": {"app.kubernetes.io/name": "prometheus"}},
    }
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": "forge-only-cortex", "namespace": NAMESPACE},
        "spec": {
            "podSelector": {"matchLabels": {"app.kubernetes.io/part-of": PART_OF}},
            "policyTypes": ["Ingress", "Egress"],
            "ingress": [{"from": [*clients, scraper], "ports": ports}],
            "egress": [],
        },
    }


def render(cat: Catalogue) -> list[Doc]:
    docs: list[Doc] = [
        {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {
                "name": NAMESPACE,
                "labels": {"pod-security.kubernetes.io/enforce": "restricted"},
            },
        },
        {
            "apiVersion": "scheduling.k8s.io/v1",
            "kind": "PriorityClass",
            "metadata": {"name": PRIORITY_CLASS},
            "value": 1_000_000,
            "preemptionPolicy": "PreemptLowerPriority",
            "description": "Forge model servers: evicted last, after CI, staging and batch.",
        },
        *_model_storage(),
        _network_policy(cat),
    ]
    for name, server in cat.production_servers.items():
        docs += [_deployment(cat, name, server), _service(name, server)]
    return docs


def main(argv: list[str] | None = None) -> int:
    """Render all manifests, or with ``--args <server>`` print that server's vLLM command line."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) not in (1, 3) or (len(args) == 3 and args[1] != "--args"):
        sys.stderr.write(
            "usage: python -m utinix.cortex.manifests <catalogue.yaml> [--args <server>]\n"
        )
        return 2
    try:
        cat = load_catalogue(args[0])  # enforces the memory budget
    except CatalogueError as exc:
        sys.stderr.write(f"FAIL {exc}\n")
        return 1
    if len(args) == 3:
        server = cat.servers.get(args[2])
        if server is None:
            sys.stderr.write(f"FAIL unknown server {args[2]!r}\n")
            return 1
        sys.stdout.write(shlex.join(vllm_args(args[2], server)) + "\n")
        return 0
    header = f"# Generated from {args[0]} by utinix.cortex.manifests. Do not edit.\n"
    body: str = yaml.safe_dump_all(render(cat), sort_keys=False)  # pyright: ignore[reportUnknownMemberType] - types-pyyaml leaves safe_dump_all partly untyped
    sys.stdout.write(header + body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
