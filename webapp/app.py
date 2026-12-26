"""The web screens: Home, Data in, Run, Results, Mentor review, Data out, Settings.

Local use: `python -m webapp` and open http://127.0.0.1:5000. It only listens on this computer.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.utils import secure_filename

from tf_eval.accuracy.compare import align_keys, compare_model, results_from_saved
from tf_eval.evaluation.prompt_builder import PROMPT_VERSION
from tf_eval.importing import columns as C
from tf_eval.importing.checks import run_checks
from tf_eval.knowledge.rubric import RATINGS, RUBRIC_SET, available_assignments, load_rubric
from tf_eval.outputs.accuracy_report import write_accuracy_report
from tf_eval.outputs.comparison_workbook import write_comparison_workbook
from tf_eval.outputs.evaluation_log import write_evaluation_log
from tf_eval.outputs.platform_workbook import write_platform_workbook
from tf_eval.settings import CONFIG_DIR, DB_PATH, INPUT_DIR, OUTPUT_DIR, PS_DESCRIPTIONS, PS_INDEX

from . import core
from .core import STATUS_LABEL, runner, short_model, store

PAGE = 40
SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}

# What each check means and what the run does about it, in plain words. Only things the engine really does.
CHECK_INFO = {
    "MISSING_REQUIRED": ("A required value is empty", "The row is skipped. Fix the value in the Excel file and load it again."),
    "UNKNOWN_ASSIGNMENT": ("The submission name is not Assignment 1, 2 or 3", "The row is skipped, because there is no rubric for it."),
    "LINK_NOT_URL": ("The link cell holds text that is not a web address", "The row is skipped, because there is nothing to download."),
    "MULTIPLE_URLS": ("More than one link in one cell", "The first link is used."),
    "TEST_ACCOUNT": ("Looks like a platform test account", "Rows with a talentfarm.ai email are skipped. Others (a name starting with Candidate) are evaluated, so check them."),
    "PS_ID_BAD_FORMAT": ("A problem id is not 4 letters or digits", "Excel may have changed it. The row is evaluated, but its problem may not be matched to the right description."),
    "PS_ID_MULTIPLE_NAMES": ("One problem id appears with different names", "Each row is evaluated with its own name. A typo in a name is the usual cause."),
    "LINK_SHARED_ACROSS_TEAMS": ("The same link was submitted by different teams", "Rows are evaluated. Either a link was pasted by mistake or one team copied another."),
    "DUPLICATE_SUBMISSION_KEY": ("Two rows are the same submission", "Only one of them can be evaluated."),
    "STUDENT_ID_BLANK": ("A student id is empty", "The row is evaluated and identified by the student's name."),
    "TEAM_NAME_BLANK": ("A team name is empty", "The row is evaluated and the feedback says “your team”."),
    "TEAM_NAME_MULTIPLE_PS": ("One team name is used for different problems", "Often different teams with the same name. Rows are evaluated."),
    "REPEATED_SUBMISSION": ("A team has several rows for one assignment", "A resubmission, or several members submitting. Each row is evaluated."),
}
SKIP_REASONS = {"no_rubric": "No rubric for the assignment", "missing": "A required value is empty",
                "test_account": "Platform test account", "no_link": "No web address in the link cell"}


def create_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = os.urandom(16)  # only used for flash messages; the app is local
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
    app.jinja_env.filters["short_model"] = short_model

    @app.context_processor
    def common():
        t = core.table()
        return {"short_model": short_model, "STATUS_LABEL": STATUS_LABEL, "RATINGS": RATINGS, "busy": runner.busy,
                "workbook_name": Path(core.load_state()["workbook"]).name if t else None,
                "questions": lambda a: load_rubric(a).questions if a in available_assignments() else [],
                "rating_index": lambda r: RATINGS.index(r) if r in RATINGS else -1,
                "rating_code": lambda r: {"Outstanding": "O", "Very Good": "VG", "Good": "G", "Needs Improvement": "NI",
                                          "Incomplete": "IN"}.get(r, "")}

    # ---------------- Home ----------------
    @app.get("/")
    def home():
        subs = core.submissions()
        models = store.models()
        evaluated = {m: sum(m in s.results for s in subs) for m in models}
        flagged = [s for s in subs if core.needs_review(s) and not s.review]
        reviewed = sum(bool(s.review) for s in subs)
        failed = [s for s in subs if not s.results and s.problem]
        if not subs:
            nxt = ("Add your submissions file", url_for("data"), "Nothing is loaded yet.")
        elif not any(s.results for s in subs):
            nxt = ("Start an evaluation", url_for("run"), "The submissions are loaded but none have been evaluated.")
        elif flagged:
            nxt = (f"Review {len(flagged)} submission{'s' if len(flagged) != 1 else ''}", url_for("review"),
                   "These were flagged by the checks or the models disagree.")
        else:
            nxt = ("Export the results", url_for("export"), "Everything evaluated has been looked at.")
        board = [{"a": a, "n": sum(s.assignment == a for s in subs),
                  "done": {m: sum(s.assignment == a and m in s.results for s in subs) for m in models}}
                 for a in sorted({s.assignment for s in subs if s.assignment})]
        return render_template("home.html", subs=subs, models=models, evaluated=evaluated, flagged=flagged, reviewed=reviewed,
                               failed=failed, nxt=nxt, board=board, job=runner.job, manual=len(core.manual_rows()))

    # ---------------- Data in ----------------
    @app.get("/data")
    def data():
        t = core.table()
        groups, per_a, ready, done = [], [], None, {}
        if t:
            by_code: dict[str, dict] = {}
            for f in run_checks(t.rows):
                g = by_code.setdefault(f.code, {"code": f.code, "severity": f.severity, "items": [], "rows": set()})
                g["items"].append(f)
                g["rows"].update(f.rows)
            groups = sorted(by_code.values(), key=lambda g: (SEVERITY_ORDER.get(g["severity"], 3), -len(g["rows"])))
            for g in groups:
                g["title"], g["effect"] = CHECK_INFO.get(g["code"], (g["code"], ""))
            for a in sorted({core.assignment_number(r.get(C.SUBMISSION_NAME)) for r in t.rows} - {None}):
                rows = [r for r in t.rows if core.assignment_number(r.get(C.SUBMISSION_NAME)) == a]
                per_a.append({"a": a, "rows": len(rows), "ready": core.readiness(rows)["ready"], "rubric": a in available_assignments()})
            ready = core.readiness(t.rows)
            subs = core.submissions()
            done = {m: sum(m in s.results for s in subs) for m in store.models()}
        manual = core.manual_rows()
        state = core.load_state()
        return render_template(
            "data.html", t=t, groups=groups, per_a=per_a, ready=ready, done=done, skip_reasons=SKIP_REASONS,
            wb=core.file_info(Path(state["workbook"])) if state.get("workbook") else None, library=core.upload_library(),
            manual=manual, manual_files=[{**(core.file_info(Path(p)) or {"name": Path(p).name, "size": "", "when": ""}),
                                          "rows": sum(m.source == Path(p).name for m in manual)} for p in state.get("manual", [])],
            manual_issues=[(m.excel_row, m.source, i) for m in manual for i in m.issues][:40],
            ps_index=core.file_info(PS_INDEX), ps_desc=core.file_info(PS_DESCRIPTIONS))

    def _save_upload(file, folder: Path, name: str | None = None) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / (name or secure_filename(file.filename))
        file.save(dest)
        return dest

    @app.post("/data/workbook")
    def upload_workbook():
        f = request.files.get("file")
        if not f or not f.filename.lower().endswith(".xlsx"):
            flash("Choose an Excel file (.xlsx) with the submissions.", "error")
            return redirect(url_for("data"))
        dest = _save_upload(f, core.UPLOAD_DIR)
        try:
            t = core.read_source_table(dest)
        except Exception as e:
            dest.unlink(missing_ok=True)
            flash(f"This file could not be read as a submissions list: {e}", "error")
            return redirect(url_for("data"))
        core.save_state(workbook=str(dest))
        flash(f"Uploaded and read {len(t.rows)} submissions from {dest.name}. Results already saved are kept and appear "
              "for any submission that is also in this file.", "ok")
        return redirect(url_for("data"))

    @app.post("/data/workbook/use")
    def use_workbook():
        name = secure_filename(request.form.get("name", ""))
        path = core.UPLOAD_DIR / name
        if not name or not path.exists():
            flash("That file is no longer in the uploads folder.", "error")
        else:
            core.save_state(workbook=str(path))
            flash(f"Now working on {name}.", "ok")
        return redirect(url_for("data"))

    @app.post("/data/manual")
    def upload_manual():
        files = [f for f in request.files.getlist("file") if f.filename.lower().endswith(".xlsx")]
        if not files:
            flash("Choose one or more Excel files (.xlsx) with the mentors' grades.", "error")
            return redirect(url_for("data"))
        paths = list(core.load_state().get("manual", []))
        for f in files:
            dest = _save_upload(f, core.UPLOAD_DIR / "manual")
            try:
                core.load_manual(dest)
            except Exception as e:
                dest.unlink(missing_ok=True)
                flash(f"{f.filename} could not be read as mentor grades: {e}", "error")
                continue
            if str(dest) not in paths:
                paths.append(str(dest))
            flash(f"Added {dest.name}.", "ok")
        core.save_state(manual=paths)
        return redirect(url_for("data"))

    @app.post("/data/manual/remove")
    def remove_manual():
        name = request.form.get("name", "")
        paths = [p for p in core.load_state().get("manual", []) if Path(p).name != name]
        core.save_state(manual=paths)
        flash(f"Removed {name} from the comparison. The file itself is kept.", "ok")
        return redirect(url_for("data"))

    @app.post("/data/problems")
    def upload_problems():
        wanted = {"index": (PS_INDEX, ".xlsx"), "descriptions": (PS_DESCRIPTIONS, ".docx")}
        saved = []
        for field, (dest, ext) in wanted.items():
            f = request.files.get(field)
            if f and f.filename:
                if not f.filename.lower().endswith(ext):
                    flash(f"The {field} file must be a {ext} file.", "error")
                    continue
                _save_upload(f, dest.parent, dest.name)
                saved.append(field)
        if saved:
            flash("Saved the problem statement " + " and ".join(saved) + ".", "ok")
        return redirect(url_for("data"))

    # ---------------- Run ----------------
    @app.get("/run")
    def run():
        t = core.table()
        counts = {}
        if t:
            for a in available_assignments():
                counts[a] = sum(1 for r in t.rows if core.assignment_number(r.get(C.SUBMISSION_NAME)) == a and core._evaluable(r))
        return render_template("run.html", t=t, counts=counts, models=core.models_known(),
                               keys={m: core.key_ready(m) for m in core.models_known()}, job=runner.job, history=runner.history[:8])

    def _selection():
        a = [int(x) for x in request.values.getlist("assignment")]
        n = int(request.values.get("per_assignment") or 0) or None
        models = request.values.getlist("model")
        return core.pick_rows(a, n), models, request.values.get("force") in ("1", "on", "true")

    @app.get("/api/estimate")
    def api_estimate():
        rows, models, force = _selection()
        return jsonify(rows=len(rows), models=core.estimate(rows, models, force))

    @app.post("/api/run/start")
    def api_start():
        rows, models, force = _selection()
        workers = max(1, min(8, int(request.values.get("workers") or 2)))
        if not rows or not models:
            return jsonify(error="Choose at least one assignment and one model."), 400
        missing = [short_model(m) for m in models if not core.key_ready(m)]
        if missing:
            return jsonify(error=f"No API key is set for {', '.join(missing)}. Add it to the .env file and restart this app."), 400
        try:
            job = runner.start(rows, models, workers, force)
        except RuntimeError as e:
            return jsonify(error=str(e)), 409
        return jsonify(job.public())

    @app.post("/api/run/stop")
    def api_stop():
        runner.stop()
        return jsonify(runner.job.public() if runner.job else {})

    @app.get("/api/job")
    def api_job():
        return jsonify(runner.job.public() if runner.job else None)

    # ---------------- Results ----------------
    @app.get("/results")
    def results():
        subs = core.submissions()
        a = request.args.get("a", type=int)
        f = request.args.get("f", "all")
        q = request.args.get("q", "").strip().lower()
        sel = [s for s in subs
               if (not a or s.assignment == a)
               and (not q or q in " ".join([s.student, s.team, s.ps, s.row.get(C.STUDENT_ID)]).lower())
               and (f == "all"
                    or (f == "flagged" and s.all_flags)
                    or (f == "disagree" and s.models_disagree)
                    or (f == "unreviewed" and core.needs_review(s) and not s.review)
                    or (f == "reviewed" and s.review)
                    or (f == "failed" and not s.results))]
        page = max(1, request.args.get("page", 1, type=int))
        pages = max(1, -(-len(sel) // PAGE))
        sources = (["manual"] if any(s.manual for s in subs) else []) + store.models()
        return render_template("results.html", subs=sel[(page - 1) * PAGE: page * PAGE], total=len(sel), all_total=len(subs),
                               page=page, pages=pages, a=a, f=f, q=q, sources=sources, assignments=available_assignments(),
                               args={k: v for k, v in request.args.items() if k != "page"})

    @app.get("/results/<key>")
    def detail(key):
        s = core.get_submission(key)
        if not s:
            abort(404)
        qs = core.load_rubric(s.assignment).questions if s.assignment in available_assignments() else []
        sources = (["manual"] if s.manual else []) + list(s.results)
        return render_template("detail.html", s=s, qs=qs, sources=sources, attempts=store.attempts_for(key),
                               reviewer=core.load_state().get("reviewer", ""),
                               reviews=store.reviews(key), rubric=load_rubric(s.assignment) if qs else None)

    @app.post("/results/<key>/review")
    def save_review(key):
        s = core.get_submission(key)
        if not s:
            abort(404)
        base = request.form.get("based_on", "")
        decision = request.form.get("decision") or None
        ratings = {q.id: request.form[f"rating_{q.id}"] for q in core.load_rubric(s.assignment).questions
                   if request.form.get(f"rating_{q.id}") in RATINGS
                   and request.form.get(f"rating_{q.id}") != (s.ratings(base) or {}).get(q.id)}
        if decision == s.decision(base):
            decision = None
        reviewer = request.form.get("reviewer", "").strip()
        note = request.form.get("note", "").strip()
        if not (decision or ratings or note or request.form.get("confirm")):
            flash("Nothing to save. Change a rating or the decision, add a note, or confirm the AI's answer.", "error")
            return redirect(url_for("detail", key=key) + "#review")
        core.save_state(reviewer=reviewer)
        store.add_review(key, reviewer, base, decision, ratings, note)
        flash("Review saved. The model's original answer is unchanged.", "ok")
        nxt = request.form.get("next")
        return redirect(nxt if nxt and nxt.startswith("/") else url_for("detail", key=key))

    # ---------------- Mentor review ----------------
    @app.get("/review")
    def review():
        subs = core.submissions()
        tab = request.args.get("tab", "todo")
        todo = [s for s in subs if core.needs_review(s) and not s.review]
        done = [s for s in subs if s.review]
        shown = todo if tab == "todo" else done
        return render_template("review.html", shown=shown, todo=len(todo), done=len(done), tab=tab, why=core.needs_review)

    # ---------------- Data out ----------------
    def _stamp():
        return datetime.now().strftime("%Y%m%d_%H%M%S")

    @app.get("/export")
    def export():
        subs = core.submissions()
        return render_template("export.html", models=store.models(), have_manual=bool(core.manual_rows()), have_rows=bool(subs),
                               folder=OUTPUT_DIR)

    @app.post("/export/<kind>")
    def make_export(kind):
        t = core.table()
        if t is None:
            flash("Load a submissions file first.", "error")
            return redirect(url_for("export"))
        models = request.form.getlist("model") or store.models()
        prices = core.pricing()
        out_dir = OUTPUT_DIR / "ui_exports"
        stamp = _stamp()
        try:
            if kind in ("platform", "log"):
                model = models[0]
                saved = store.saved_results(model, PROMPT_VERSION)
                if kind == "platform":
                    path, _ = write_platform_workbook(t.rows, saved, out_dir / f"Platform_Evaluation_{short_model(model)}_{stamp}.xlsx")
                else:
                    path = write_evaluation_log(t.rows, saved, model, out_dir / f"Evaluation_Log_{short_model(model)}_{stamp}.xlsx",
                                                prices, attempts=store.latest_attempts())
            elif kind in ("accuracy", "comparison"):
                manual = core.manual_rows()
                if not manual:
                    flash("Add the mentors' grades on the Data in page first.", "error")
                    return redirect(url_for("export"))
                results = {m: results_from_saved(store.saved_results(m, PROMPT_VERSION)) for m in models}
                align_keys(manual, {k: r for res in results.values() for k, r in res.items()})
                if kind == "accuracy":
                    runs = [(m, results[m], compare_model(m, manual, results[m])) for m in models]
                    path = write_accuracy_report(manual, runs, prices, out_dir / f"Accuracy_{stamp}.xlsx")
                else:
                    path = write_comparison_workbook(t.rows, manual, results, prices, out_dir / f"Manual_vs_models_{stamp}.xlsx")
            else:
                abort(404)
        except Exception as e:
            flash(f"The file could not be made: {type(e).__name__}: {e}", "error")
            return redirect(url_for("export"))
        return send_file(path, as_attachment=True, download_name=Path(path).name)

    # ---------------- Settings ----------------
    @app.get("/settings")
    def settings():
        rubrics = []
        for a in available_assignments():
            r = load_rubric(a)
            rubrics.append({"a": a, "title": r.title, "questions": len(r.questions), "status": r.has_status,
                            "threshold": r.accept_min_good_or_above, "individual": r.individual})
        aliases = CONFIG_DIR / "problem_aliases.json"
        try:
            alias_count = len(json.loads(aliases.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            alias_count = 0
        keys = {"Gemini": bool(os.environ.get("GEMINI_API_KEY")), "OpenAI (Luna)": bool(os.environ.get("OPENAI_API_KEY"))}
        return render_template("settings.html", p=core.pricing(), rubrics=rubrics, prompt=PROMPT_VERSION, rubric_set=RUBRIC_SET,
                               aliases=alias_count, keys=keys, db=DB_PATH, db_kb=DB_PATH.stat().st_size // 1024 if DB_PATH.exists() else 0,
                               counts=store.counts(), state=core.load_state())

    @app.post("/settings/pricing")
    def save_pricing():
        path = CONFIG_DIR / "pricing.json"
        d = json.loads(path.read_text(encoding="utf-8"))
        try:
            d["usd_to_inr"] = float(request.form["usd_to_inr"])
            for m in d["models"]:
                d["models"][m]["input_per_million_usd"] = float(request.form[f"in_{m}"])
                d["models"][m]["output_per_million_usd"] = float(request.form[f"out_{m}"])
        except (KeyError, ValueError):
            flash("Every price and the exchange rate must be a number.", "error")
            return redirect(url_for("settings"))
        d["as_of"] = datetime.now().strftime("%Y-%m-%d")
        path.write_text(json.dumps(d, indent=2), encoding="utf-8")
        flash("Prices saved. New cost estimates use them straight away.", "ok")
        return redirect(url_for("settings"))

    @app.post("/settings/reviewer")
    def save_reviewer():
        core.save_state(reviewer=request.form.get("reviewer", "").strip())
        flash("Saved.", "ok")
        return redirect(url_for("settings"))

    return app
