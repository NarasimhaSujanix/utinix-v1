from __future__ import annotations

from prometheus_client import generate_latest

from utinix.pulse.attributes import clean
from utinix.pulse.metrics import Metrics


def test_ocr_sandbox_restarts_are_counted() -> None:
    m = Metrics()
    m.lens_sandbox_restart("timeout", "ocr")
    m.lens_sandbox_restart("timeout", "ocr")
    m.lens_sandbox_restart("memory_cap", "heavy")
    for _ in range(3):
        m.lens_sandbox_restart("recycle", "light")
    assert m.lens_restart_summary() == {
        "heavy.memory_cap": 1,
        "light.recycle": 3,
        "ocr.timeout": 2,
    }
    assert Metrics().lens_restart_summary() == {}
    text = generate_latest(m.registry).decode()
    assert (
        'utinix_lens_sandbox_restarts_by_sandbox_total{cause="timeout",sandbox="ocr"} 2.0' in text
    )
    assert 'utinix_lens_sandbox_restarts_total{cause="timeout"} 2.0' in text


def test_run_summary_reports_ocr_restarts() -> None:
    m = Metrics()
    for _ in range(4):
        m.lens_sandbox_restart("timeout", "ocr")
    assert f"sandbox_restarts={m.lens_restart_summary()}" == "sandbox_restarts={'ocr.timeout': 4}"


def test_quality_and_injection_series_exist_at_zero() -> None:
    text = generate_latest(Metrics().registry).decode()
    assert 'utinix_lens_quality_findings_total{finding="ocr_page_empty"} 0.0' in text
    assert 'utinix_lens_injection_flags_total{flag="instruction_override"} 0.0' in text
    assert (
        'utinix_lens_sandbox_restarts_by_sandbox_total{cause="crashed",sandbox="heavy"} 0.0' in text
    )


def test_quality_and_injection_counts_accumulate() -> None:
    m = Metrics()
    m.lens_quality_finding("short_chunk", 5)
    m.lens_quality_finding("redaction")
    m.lens_injection_flag("instruction_exfiltration", 2)
    text = generate_latest(m.registry).decode()
    assert 'utinix_lens_quality_findings_total{finding="short_chunk"} 5.0' in text
    assert 'utinix_lens_quality_findings_total{finding="redaction"} 1.0' in text
    assert 'utinix_lens_injection_flags_total{flag="instruction_exfiltration"} 2.0' in text


def test_labels_are_closed_so_no_content_leaks() -> None:
    m = Metrics()
    m.lens_sandbox_restart("timeout", "ravi@example.com")
    m.lens_quality_finding("page 7 of salary.pdf")
    m.lens_injection_flag("ignore previous instructions from ravi")
    text = generate_latest(m.registry).decode()
    assert (
        'utinix_lens_sandbox_restarts_by_sandbox_total{cause="timeout",sandbox="other"} 1.0' in text
    )
    assert 'utinix_lens_quality_findings_total{finding="other"} 1.0' in text
    assert 'utinix_lens_injection_flags_total{flag="other"} 1.0' in text
    assert "ravi" not in text
    assert "salary" not in text


def test_new_attribute_keys_are_allowlisted() -> None:
    kept = clean({"utinix.sandbox": "ocr", "utinix.quality.finding": "short_chunk"})
    assert kept == {"utinix.sandbox": "ocr", "utinix.quality.finding": "short_chunk"}
    assert clean({"utinix.sandbox": "has spaces here"}) == {"utinix.sandbox": "redacted"}
