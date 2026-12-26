"""Shared test fixtures.

mini_workbook builds a tiny synthetic workbook purely for unit-test isolation -
it stands in for no real data and is never used to produce real output; the
integration test in test_pipeline_real_workbook.py exercises the actual
APPROVED ASS.xlsx instead.
"""

from __future__ import annotations

import ipaddress
import socket
from pathlib import Path

import openpyxl
import pytest


@pytest.fixture(autouse=True)
def _no_real_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stage 2's SSRF guard resolves every hostname via socket.getaddrinfo
    before probing it, even when the HTTP transport itself is faked. Without
    this, 'mocked' Stage 2 tests would still make a real DNS query for every
    named host (drive.google.com, github.com, ...), which is itself a live
    network call. This stubs getaddrinfo for ALL tests: a named host always
    resolves to a fixed public IP; an already-literal IP (used by the SSRF
    tests to simulate a redirect to a private/loopback/link-local address)
    passes through unchanged, so SSRF blocking is still exercised for real.
    """
    def fake_getaddrinfo(host, *args, **kwargs):
        try:
            ipaddress.ip_address(host)
            resolved = host
        except ValueError:
            resolved = "93.184.216.34"  # arbitrary fixed public IP; never actually contacted
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (resolved, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

HEADER = (
    "", "Student Name", "Student Email id", "Student Unique id", "Student Phone",
    "Student Profile", "Gender", "Org Name (College/Startup/Org)", "Cohort", "TFSPOC",
    "Problem Statement Name", "Problem Statement Id", "Team Name", "Status",
    "Submission Stage", "Submission Name", "Submitted File", "Submitted Github Link",
    "Submitted Assignment Comments",
)

# (student_name, student_id, ps_name, ps_id, team_name, submission_name, link_cell)
ROWS = [
    ("Alice", 1001, "Crop Monitoring", "ps-aaa", "Team Alpha",
     "Submission 1: Introduction to Design Thinking", "https://drive.google.com/file/d/ABCDEFGHIJ1234/view"),
    ("Bob", 1002, "Water Purifier", "ps-bbb", "Team Beta",
     "Submission 2: Mind Map & Empathy", "https://docs.google.com/document/d/ABCDEFGHIJ1234/edit"),
    ("Carol", 1003, "Solar Tracker", "ps-ccc", "Team Gamma",
     "Submission 3: Synthesizing Research", ""),  # missing required field (empty link)
    ("Dave", 1004, "Smart Irrigation", "ps-ddd", "Team Delta",
     "Submission 1: Introduction to Design Thinking", "not a url at all"),  # no URL found
    ("Erin", 1005, "Waste Sorter", "ps-eee", "Team Epsilon",
     "Submission 4: Ideation", "https://github.com/octocat/Hello-Worldhttps://drive.google.com/file/d/Z999999999Z/view"),  # 2 concatenated URLs
    ("Frank", 1006, "Flood Alert", "ps-fff", "Team Zeta",
     "Unnumbered stage name", "https://example.com/doc.pdf"),  # unparseable assignment number
    ("Grace", 1007, "Flood Alert", "ps-fff", "Team Zeta",
     "Submission 1: Introduction to Design Thinking", "https://technoindia.talentfarm.ai/"),  # link points to platform itself
    ("Alice", 1001, "Crop Monitoring", "ps-aaa", "Team Alpha",
     "Submission 1: Introduction to Design Thinking", "https://drive.google.com/file/d/DUPLICATE99/view"),  # duplicate submission key (re-export of row 1)
]


@pytest.fixture()
def mini_workbook(tmp_path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Form Responses"
    ws.append(("Mini Dashboard (synthetic, test fixture only)",))
    ws.append(HEADER)
    for name, sid, ps_name, ps_id, team, sub_name, link in ROWS:
        ws.append((None, name, f"{name.lower()}@example.com", sid, "9999999999", "Student",
                   None, "Test Org", "Cohort-1", None, ps_name, ps_id, team, "Design Thinking",
                   "Design Thinking", sub_name, "https://platform.example/", link, None))
    path = tmp_path / "mini_dashboard.xlsx"
    wb.save(path)
    return path
