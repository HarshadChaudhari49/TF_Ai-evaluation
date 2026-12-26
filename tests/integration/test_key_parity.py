"""The evaluation engine and the ingestion agent must compute the same submission key, including with a blank student id."""

import pytest
from ingestion_agent import columns as ic
from ingestion_agent.excel_reader import SourceRow as IngestRow
from ingestion_agent.identity import submission_key as ingestion_key
from tf_eval.identity.submission_key import submission_key as engine_key
from tf_eval.importing import columns as ec
from tf_eval.importing.excel_reader import SourceRow as EngineRow


@pytest.mark.parametrize("student_id,name", [("7624", "Srijita Ghosh"), ("", "Srijita Ghosh"), ("  ", "  Srijita   GHOSH "), ("", "")])
def test_same_key_from_both_packages(student_id, name):
    values = {ec.STUDENT_ID: student_id, ec.STUDENT_NAME: name, ec.TEAM_NAME: "The Varunas", ec.PS_NAME: "Disaster Alerts",
              ec.PS_ID: "398f", ec.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking"}
    assert ic.STUDENT_ID == ec.STUDENT_ID and ic.STUDENT_NAME == ec.STUDENT_NAME
    assert engine_key(EngineRow(5, dict(values))).digest == ingestion_key(IngestRow(5, dict(values))).digest


def test_both_packages_accept_a_blank_id_when_the_name_is_there():
    get = lambda c: {ec.PS_NAME: "x", ec.PS_ID: "y", ec.TEAM_NAME: "t", ec.SUBMISSION_NAME: "s", ec.SUBMITTED_LINK: "l",
                     ec.STUDENT_ID: "", ec.STUDENT_NAME: "Asha"}.get(c, "")
    assert ec.missing_values(get) == [] and ic.missing_values(get) == []
