import pytest

from tf_eval.knowledge.problem_bank import ProblemBank, ProblemEntry, norm_title


def bank():
    return ProblemBank([
        ProblemEntry(18, "Crop Monitoring", "Farmers need to spot crop problems early.", True),
        ProblemEntry(101, "Smart Grids", "Household meter shows only the total.", True),
        ProblemEntry(102, "Smart Grids", "Grid operators must balance supply and demand.", True),
        ProblemEntry(9, "Short One", "Only a subtitle.", False),
    ])


def test_titles_match_ignoring_case_quotes_spaces_and_numbering_suffix():
    assert norm_title('  "My  Idea" ') == "my idea"
    assert norm_title("Smart Grids (2)") == "smart grids"


def test_single_match_returns_its_text():
    assert bank().describe("crop  monitoring") == "Farmers need to spot crop problems early."


def test_shared_title_gives_every_option_and_asks_the_model_to_choose():
    text = bank().describe("Smart Grids")
    assert "Option A" in text and "Option B" in text
    assert "Household meter" in text and "balance supply" in text
    assert "alignment_note" in text


def test_unknown_name_gives_nothing():
    assert bank().describe("Something Else") is None


def test_a_heading_with_no_space_after_the_number_is_still_a_section(tmp_path):
    import docx

    from tf_eval.knowledge.problem_bank import _read_document

    d = docx.Document()
    for line in ["PS-036 Emergency Blood Donation", "Description one.", "PS-160Children Navigating Digital Content",
                 "Description two.", "PS-043Financial Inclusion -Farmers", "Description three."]:
        d.add_paragraph(line)
    d.save(tmp_path / "d.docx")
    found = {e.number: (e.title, e.text) for e in _read_document(tmp_path / "d.docx")}
    assert found[36] == ("Emergency Blood Donation", "Description one.")
    assert found[160] == ("Children Navigating Digital Content", "Description two.")
    assert norm_title(found[43][0]) == norm_title("Financial Inclusion - Farmers")


def test_hyphen_spacing_does_not_change_a_title():
    assert norm_title("Pet-Friendly Rentals") == norm_title("Pet - Friendly  Rentals")


# ---- the agreed flow: title (index or Word heading) -> PS number -> Word section, with two safe fallbacks ----
from tf_eval.knowledge.problem_bank import NOT_FOUND, PARTIAL, SAME_ID, TITLE


def realistic_bank():
    entries = [
        ProblemEntry(18, "Crop Monitoring", "Computer vision helps farmers watch crop health.", True),  # Word heading
        ProblemEntry(45, "Food Ingredients Transparency", "People cannot tell what is in their food.", True),
        ProblemEntry(60, "Vehicle and Property Damage Verification", "Insurers need to verify damage.", True),
        ProblemEntry(101, "Smart Grids", "Household meter.", True), ProblemEntry(102, "Smart Grids", "Grid balancing.", True),
    ]
    return ProblemBank(entries, aliases={norm_title("Crop monitoring using Computer Vision"): 18})


def test_a_title_known_from_the_index_or_the_word_heading_reaches_the_same_section():
    b = realistic_bank()
    for name in ("Crop Monitoring", "Crop monitoring using Computer Vision"):
        r = b.resolve(name)
        assert r.method == TITLE and r.entries[0].number == 18 and r.note == ""


def test_a_partial_title_is_accepted_only_when_one_problem_fits():
    b = realistic_bank()
    r = b.resolve("Vehicle and Property damage verification for Insurance claims")
    assert r.method == PARTIAL and r.entries[0].number == 60 and "PS-060" in r.note
    assert b.display_name("Vehicle and Property damage verification for Insurance claims") == "Vehicle and Property Damage Verification"
    assert b.resolve("Smart").method == NOT_FOUND  # too short to match by overlap
    assert b.resolve("Property").method == NOT_FOUND


def test_a_slip_in_the_problem_cell_is_resolved_from_the_same_platform_id_elsewhere():
    b = realistic_bank()
    b.learn_ids([("35fd", "Food Ingredients Transparency"), ("9999", "VisionX")])  # 9999: unknown name, learns nothing
    r = b.resolve("VisionX", "35FD")
    assert r.method == SAME_ID and r.entries[0].number == 45
    assert "data-entry slip" in b.describe("VisionX", "35fd") and "Food Ingredients" in b.describe("VisionX", "35fd")
    assert b.display_name("VisionX", "35fd") == "Food Ingredients Transparency"
    assert b.resolve("VisionX", "1234").method == NOT_FOUND and b.describe("VisionX", "1234") is None


def test_a_platform_id_that_points_to_two_different_problems_is_not_guessed():
    b = realistic_bank()
    b.learn_ids([("aaaa", "Crop Monitoring"), ("aaaa", "Food Ingredients Transparency")])
    assert b.resolve("Slip", "aaaa").method == NOT_FOUND


def test_shared_titles_still_send_every_description():
    r = realistic_bank().resolve("Smart Grids")
    assert r.method == TITLE and {e.number for e in r.entries} == {101, 102}


def test_confirmed_aliases_are_loaded_and_a_bad_one_is_an_error(tmp_path):
    import json

    import pytest

    from tf_eval.knowledge.problem_bank import _read_aliases

    f = tmp_path / "a.json"
    f.write_text(json.dumps({"aliases": [{"name": "Plan Recommendation Assistant (Pricing Bot)", "ps_number": 79}]}), encoding="utf-8")
    assert _read_aliases(f, {79}) == {norm_title("Plan Recommendation Assistant (Pricing Bot)"): 79}
    with pytest.raises(ValueError):
        _read_aliases(f, {1, 2})  # points at a number that is not in the index
    assert _read_aliases(tmp_path / "missing.json", {79}) == {}


def test_the_real_alias_file_resolves_the_confirmed_name():
    from tf_eval.settings import PS_DESCRIPTIONS, PS_INDEX

    if not (PS_INDEX.exists() and PS_DESCRIPTIONS.exists()):
        pytest.skip("problem files are not in data/input")
    from tf_eval.knowledge.problem_bank import load_problem_bank

    r = load_problem_bank(PS_INDEX, PS_DESCRIPTIONS).resolve("Plan Recommendation Assistant (Pricing Bot)")
    assert [e.number for e in r.entries] == [79] and r.entries[0].full
