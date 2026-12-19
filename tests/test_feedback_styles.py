from tf_eval.evaluation.prompt_builder import (
    FEEDBACK_STYLES, ProblemContext, build_task, feedback_style_for, load_system_prompt,
)
from tf_eval.knowledge.rubric import load_rubric

PS = ProblemContext("fc98", "Crop Monitoring")


def test_style_is_deterministic_for_the_same_submission():
    assert feedback_style_for("abc123") == feedback_style_for("abc123")


def test_styles_spread_across_many_submissions():
    used = {feedback_style_for(f"key-{i}") for i in range(300)}
    assert len(used) == len(FEEDBACK_STYLES) >= 6  # every style gets used


def test_task_gives_the_team_name_and_a_style_only_when_asked():
    r = load_rubric(1)
    with_style = build_task(r, PS, "Future Engineers", style_seed="k1")
    assert "Feedback style for this team" in with_style and "Future Engineers" in with_style
    assert feedback_style_for("k1") in with_style
    assert "Feedback style" not in build_task(r, PS, "Future Engineers")


def test_system_prompt_requires_team_name_variety_and_bans_stock_openers():
    text = load_system_prompt()
    assert "team name" in text and "You have done a great job" in text and "differently" in text
    assert "never a fault" in text  # the earlier scope fix is still there
