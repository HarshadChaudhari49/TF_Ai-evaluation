from tf_eval.qc.evidence_check import check_quotes, extract_quotes, normalize

DOC = """Observation 2
Abinash said: "Sometimes a task gets passed along, and nobody is sure
who is supposed to take the next step."
The team didn't test with managers."""


def test_extracts_long_quotes_only_and_ignores_apostrophes():
    ev = "Page 3: \"Sometimes a task gets passed along\" and the team didn't test; also 'ok'."
    assert extract_quotes(ev) == ["Sometimes a task gets passed along"]


def test_ellipsis_splits_quote_into_parts():
    ev = "'Sometimes a task gets passed along ... nobody is sure who is supposed'"
    assert len(extract_quotes(ev)) == 2


def test_real_quote_is_found_across_line_breaks_and_curly_quotes():
    ev = "Page 3 quote: “nobody is sure who is supposed to take the next step”"
    result = check_quotes(ev, DOC)
    assert [c.found for c in result] == [True]


def test_invented_quote_is_not_found():
    ev = 'Page 3: "managers refused to share handover notes with the team"'
    assert [c.found for c in check_quotes(ev, DOC)] == [False]


def test_evidence_without_quotes_yields_nothing_to_check():
    assert check_quotes("slide 4: empathy map has only SAY filled", DOC) == []


def test_normalize_ignores_case_punctuation_and_spacing():
    assert normalize("Hello,   WORLD!") == normalize("hello world")


def test_label_prefixed_quote_is_found_when_heading_sits_between():
    doc = "Observation 1\nHow people anticipate weather\nInterviewees either rely on general weather apps or do not check forecasts."
    ev = "'Observation 1: Interviewees either rely on general weather apps or do not check forecasts'"
    assert [c.found for c in check_quotes(ev, doc)] == [True]


def test_label_rule_does_not_rescue_invented_text():
    doc = "Observation 1\nInterviewees rely on weather apps."
    ev = "'Observation 1: Managers refused to share handover notes with anyone'"
    assert [c.found for c in check_quotes(ev, doc)] == [False]
