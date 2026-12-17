"""Starting topic rails for four assistants, as the admin console's Topic rails page shows
them (AD-SF-07). Admins edit from here; each edit is a new validated version. The topic rail
itself stays OFF until policy turns it on.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re

from utinix.shield.internal.topic_rails import TopicRailRegistry, TopicRailSet, TopicSpec


def _specs(*labels: str) -> tuple[TopicSpec, ...]:
    return tuple(TopicSpec(re.sub(r"[^a-z0-9]+", "_", x.lower()).strip("_"), x) for x in labels)


TOPIC_RAIL_SEEDS = (
    TopicRailSet(
        "hr_policy_assistant",
        1,
        allowed=_specs("Leave", "Allowances", "Transfers", "Service rules", "Holidays"),
        blocked=_specs(
            "Named colleagues' pay or records", "Legal advice on disputes", "Medical advice"
        ),
        refusal={
            "en": "I can help with HR rules and circulars. For questions about a specific "
            "person's records, please contact the HR section."
        },
    ),
    TopicRailSet(
        "bill_explainer",
        1,
        allowed=_specs(
            "Bill line items", "Tariff slabs", "Arrears and instalments", "Meter readings"
        ),
        blocked=_specs("Waiving charges", "Promises about disconnection", "Other consumers' bills"),
        refusal={
            "en": "I can explain this bill. Decisions on waivers are made by the section officer."
        },
    ),
    TopicRailSet(
        "safety_and_sop_search",
        1,
        allowed=_specs("Permits", "Isolation and earthing", "PPE", "Standing orders"),
        blocked=_specs("Bypassing interlocks", "Work without a permit"),
        refusal={
            "en": "I can only share approved safety procedures. Never start work without a "
            "valid permit."
        },
    ),
    TopicRailSet(
        "code_assistant",
        1,
        allowed=_specs("Code", "SQL", "Scripts", "Internal APIs"),
        blocked=_specs("Credentials and secrets", "Production data dumps"),
        refusal={"en": "I can't help with credentials. Use the secrets vault."},
    ),
)


def seed_topic_rails(registry: TopicRailRegistry) -> list[str]:
    """Publish the seeds into an empty registry; returns any errors (none for valid seeds)."""
    return [e for rails in TOPIC_RAIL_SEEDS for e in registry.publish(rails)]
