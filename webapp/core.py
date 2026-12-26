"""What the screens need: the working files, the submissions joined with their results, and the background run.

No evaluation logic lives here. Everything is read from, or handed to, the engine in `tf_eval`.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from tf_eval.access.drive import fetch_public
from tf_eval.accuracy.compare import align_keys, results_from_saved
from tf_eval.accuracy.cost import Pricing, load_pricing
from tf_eval.accuracy.manual import ManualRow, load_manual
from tf_eval.cli import _evaluable
from tf_eval.evaluation.gemini import evaluate_pdf as gemini_evaluate
from tf_eval.evaluation.pipeline import EVALUATED, RowOutcome, compute_flags, evaluate_row
from tf_eval.evaluation.prompt_builder import PROMPT_VERSION, load_system_prompt
from tf_eval.evaluation.schema import EvaluationResult
from tf_eval.identity.assignments import assignment_number
from tf_eval.identity.submission_key import submission_key
from tf_eval.importing import columns as C
from tf_eval.importing.excel_reader import SourceRow, SourceTable, read_source_table
from tf_eval.knowledge.problem_bank import load_problem_bank
from tf_eval.knowledge.rubric import RATINGS, available_assignments, load_rubric
from tf_eval.outputs.saved_results import SavedResult
from tf_eval.settings import DB_DIR, DB_PATH, INPUT_DIR, PS_DESCRIPTIONS, PS_INDEX
from tf_eval.store import Store

STATE_FILE = DB_DIR / "ui_state.json"
UPLOAD_DIR = INPUT_DIR / "uploads"
STATUS_LABEL = {"ACCEPT": "Accepted", "RESUBMIT": "Re-submit"}

store = Store(DB_PATH)


# ---------- the files the screens work on ----------
def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(**changes) -> dict:
    state = {**load_state(), **changes}
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return state


_cache: dict[tuple, object] = {}


def _stamp(path: Path) -> tuple:
    return (str(path), path.stat().st_mtime_ns)


def table() -> SourceTable | None:
    p = load_state().get("workbook")
    if not p or not Path(p).exists():
        return None
    k = ("table", *_stamp(Path(p)))
    if k not in _cache:
        _cache[k] = read_source_table(p)
    return _cache[k]


def manual_rows() -> list[ManualRow]:
    paths = [Path(p) for p in load_state().get("manual", []) if Path(p).exists()]
    k = ("manual", *(_stamp(p) for p in paths))
    if k not in _cache:
        _cache[k] = [m for p in paths for m in load_manual(p)]
    return _cache[k]


def problem_bank(rows: list[SourceRow]):
    if not (PS_INDEX.exists() and PS_DESCRIPTIONS.exists()):
        return None
    k = ("bank", *_stamp(PS_INDEX), *_stamp(PS_DESCRIPTIONS))
    if k not in _cache:
        _cache[k] = load_problem_bank(PS_INDEX, PS_DESCRIPTIONS)
    bank = _cache[k]
    bank.learn_ids([(r.get(C.PS_ID), r.get(C.PS_NAME)) for r in rows] + store.known_problem_ids())
    return bank


def pricing() -> Pricing:
    return load_pricing()


def models_known() -> list[str]:
    names = set(store.models()) | set(pricing().models)
    return sorted(names)


def short_model(name: str) -> str:
    n = name.lower()
    return "Luna" if "luna" in n else "Gemini" if "gemini" in n else name


def readiness(rows: list[SourceRow]) -> Counter:
    """What will happen to each row in a run: ready, or the first reason it would be skipped."""
    from tf_eval.access.links import extract_urls

    avail, c = available_assignments(), Counter()
    for r in rows:
        a = assignment_number(r.get(C.SUBMISSION_NAME))
        if a is None or a not in avail:
            c["no_rubric"] += 1
        elif C.missing_values(r.get):
            c["missing"] += 1
        elif r.get(C.STUDENT_EMAIL).lower().endswith("@talentfarm.ai"):
            c["test_account"] += 1
        elif not extract_urls(r.get(C.SUBMITTED_LINK)):
            c["no_link"] += 1
        else:
            c["ready"] += 1
    return c


def upload_library() -> list[dict]:
    """Submissions files uploaded earlier, newest first, so one can be switched back to."""
    active = load_state().get("workbook")
    files = [p for p in UPLOAD_DIR.glob("*.xlsx")] if UPLOAD_DIR.exists() else []
    return [{"name": p.name, "size": p.stat().st_size, "when": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
             "active": str(p) == active} for p in sorted(files, key=lambda p: -p.stat().st_mtime)]


def human_size(n: int) -> str:
    return f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def file_info(path: Path) -> dict | None:
    if not path.exists():
        return None
    st = path.stat()
    return {"name": path.name, "size": human_size(st.st_size), "when": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")}


# ---------- submissions joined with results ----------
@dataclass
class Sub:
    key: str
    row: SourceRow
    assignment: int | None
    manual: ManualRow | None = None
    results: dict[str, SavedResult] = field(default_factory=dict)  # model -> saved result
    flags: dict[str, list[str]] = field(default_factory=dict)
    review: dict | None = None
    problem: str | None = None  # why it is not evaluable, if it is not

    @property
    def student(self) -> str:
        return self.row.get(C.STUDENT_NAME) or self.row.get(C.STUDENT_ID)

    @property
    def team(self) -> str:
        return self.row.get(C.TEAM_NAME)

    @property
    def ps(self) -> str:
        return self.row.get(C.PS_NAME)

    def ratings(self, source: str) -> dict[str, str] | None:
        if source == "manual":
            return self.manual.ratings if self.manual else None
        s = self.results.get(source)
        return {c["id"]: c["rating"] for c in s.data["result"]["criteria"]} if s else None

    def decision(self, source: str) -> str | None:
        if source == "manual":
            return self.manual.decision if self.manual else None
        s = self.results.get(source)
        return s.data["result"].get("decision") if s else None

    @property
    def models_disagree(self) -> bool:
        ds = {self.decision(m) for m in self.results if self.decision(m)}
        return len(ds) > 1

    @property
    def all_flags(self) -> list[str]:
        """What a mentor should look at. LIMITATIONS is left out: it is a note the model makes on most submissions
        (a PDF that cannot show video, for example) and would put nearly everything in the queue."""
        return [f"{short_model(m)}: {f}" for m, fl in self.flags.items() for f in fl if not f.startswith("LIMITATIONS")]

    @property
    def notes(self) -> list[str]:
        return [f"{short_model(m)}: {f[len('LIMITATIONS: '):]}" for m, fl in self.flags.items() for f in fl if f.startswith("LIMITATIONS")]


def _flags(s: SavedResult) -> list[str]:
    d = s.data
    rubric = load_rubric(s.assignment)
    out = RowOutcome(row_number=d.get("row", 0), key=s.key, team="", ps_name="", assignment=s.assignment, link="",
                     status=EVALUATED, result=EvaluationResult.model_validate(d["result"]), text_chars=d.get("text_chars", 0),
                     quotes_checked=d.get("quotes_checked", 0), quotes_found=d.get("quotes_found", 0))
    return compute_flags(out, rubric.has_status, rubric.accept_min_good_or_above)


def submissions() -> list[Sub]:
    """Every submission joined with its results. Rebuilt only when the file, the grades or the database change."""
    t = table()
    if t is None:
        return []
    c = store.counts()
    k = ("subs", id(t), tuple(id(m) for m in manual_rows()[:1]), len(manual_rows()), c["evaluations (all)"], c["attempts"],
         len(store.reviews()))
    if _cache.get("subs_key") != k:
        _cache["subs_key"], _cache["subs"] = k, _build_submissions(t)
    return _cache["subs"]


def _build_submissions(t: SourceTable) -> list[Sub]:
    models = store.models()
    saved = {m: store.saved_results(m, PROMPT_VERSION) for m in models}
    manual = manual_rows()
    align_keys(manual, {k: r for m in models for k, r in results_from_saved(saved[m]).items()})
    manual_by_key = {m.key: m for m in manual}
    latest_review = {r["submission_key"]: r for r in store.reviews()}
    attempts = store.latest_attempts()
    out = []
    for row in t.rows:
        key = submission_key(row).digest
        s = Sub(key, row, assignment_number(row.get(C.SUBMISSION_NAME)), manual_by_key.get(key))
        for m in models:
            if key in saved[m]:
                s.results[m] = saved[m][key]
                s.flags[m] = _flags(saved[m][key])
        s.review = latest_review.get(key)
        if not s.results:
            miss = C.missing_values(row.get)
            s.problem = (attempts.get(key, ("", ""))[1] or ("missing: " + ", ".join(miss) if miss else "")) or None
        out.append(s)
    return out


def get_submission(key: str) -> Sub | None:
    return next((s for s in submissions() if s.key == key), None)


def needs_review(s: Sub) -> list[str]:
    """Why a mentor should look at this submission (empty: nothing stands out)."""
    why = []
    if s.all_flags:
        why.append("flagged by the checks")
    if s.models_disagree:
        why.append("the models disagree")
    return why


# ---------- the background run ----------
@dataclass
class Job:
    id: str
    models: list[str]
    total: int
    workers: int
    started: float = field(default_factory=time.time)
    finished: float | None = None
    state: str = "running"  # running / stopping / done / stopped / error
    done: int = 0
    evaluated: int = 0
    cached: int = 0
    skipped: int = 0
    failed: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    current_model: str = ""
    message: str = ""
    log: deque = field(default_factory=lambda: deque(maxlen=200))
    problems: list[dict] = field(default_factory=list)

    def public(self) -> dict:
        end = self.finished or time.time()
        return {**{k: v for k, v in self.__dict__.items() if k not in ("log", "problems")}, "log": list(self.log),
                "problems": self.problems, "elapsed": round(end - self.started),
                "cost_inr": round(self.cost_usd * pricing().usd_to_inr, 2)}


class Runner:
    """One run at a time. The run lives in a background thread so the page stays usable."""

    def __init__(self) -> None:
        self.job: Job | None = None
        self.history: list[Job] = []
        self._stop = threading.Event()
        self._lock = threading.Lock()

    @property
    def busy(self) -> bool:
        return self.job is not None and self.job.state in ("running", "stopping")

    def start(self, rows: list[SourceRow], models: list[str], workers: int, force: bool) -> Job:
        with self._lock:
            if self.busy:
                raise RuntimeError("A run is already going. Stop it or wait for it to finish.")
            self._stop.clear()
            job = Job(datetime.now().strftime("%Y%m%d-%H%M%S"), models, len(rows) * len(models), workers)
            self.job = job
        threading.Thread(target=self._run, args=(job, rows, models, workers, force), daemon=True).start()
        return job

    def stop(self) -> None:
        if self.busy:
            self._stop.set()
            self.job.state = "stopping"

    def _run(self, job: Job, rows: list[SourceRow], models: list[str], workers: int, force: bool) -> None:
        try:
            system = load_system_prompt()
            bank = problem_bank(table().rows if table() else rows)
            fetcher = _fetcher(job)
            prices = pricing()
            for model in models:
                job.current_model = model
                evaluator = _evaluator(model)
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = {pool.submit(evaluate_row, r, model=model, system_prompt=system, store=store, force=force,
                                           problem_bank=bank, fetcher=fetcher, evaluator=evaluator): r for r in rows}
                    for fut in as_completed(futures):
                        if self._stop.is_set():
                            for f in futures:
                                f.cancel()
                        if fut.cancelled():
                            continue
                        r = futures[fut]
                        try:
                            o = fut.result()
                        except Exception as e:  # one bad row must never end the run
                            job.failed += 1
                            job.problems.append({"who": r.get(C.STUDENT_NAME), "model": model, "status": "failed",
                                                 "note": f"{type(e).__name__}: {e}"[:300]})
                            job.done += 1
                            continue
                        job.done += 1
                        who = f"{o.team or r.get(C.STUDENT_NAME)} · A{o.assignment}"
                        if o.status == EVALUATED:
                            if o.cached:
                                job.cached += 1
                            else:
                                job.evaluated += 1
                                u = o.usage or {}
                                job.input_tokens += int(u.get("input_tokens", 0))
                                job.output_tokens += int(u.get("output_tokens", 0))
                                try:
                                    job.cost_usd += prices.usd(model, int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0)))
                                except KeyError:
                                    pass
                            job.log.appendleft({"t": datetime.now().strftime("%H:%M:%S"), "text": f"{who} — {short_model(model)} done"
                                                f"{' (reused)' if o.cached else ''}"})
                        else:
                            if o.status == "failed":
                                job.failed += 1
                            else:
                                job.skipped += 1
                            job.problems.append({"who": who, "model": model, "status": o.status, "note": o.note})
                            job.log.appendleft({"t": datetime.now().strftime("%H:%M:%S"), "text": f"{who} — {o.status}: {o.note}"[:200]})
                if self._stop.is_set():
                    break
            job.state = "stopped" if self._stop.is_set() else "done"
        except Exception as e:
            job.state, job.message = "error", f"{type(e).__name__}: {e}"
        finally:
            job.finished = time.time()
            self.history.insert(0, job)


runner = Runner()


def _fetcher(job: Job):
    try:
        from integration.cli import _ingestion_fetcher, fetch_with_ingestion_fallback

        _ingestion_fetcher()
        return fetch_with_ingestion_fallback
    except Exception as e:
        job.log.appendleft({"t": datetime.now().strftime("%H:%M:%S"),
                            "text": f"Ingestion agent not available ({type(e).__name__}); downloading public links directly."})
        return fetch_public


def _evaluator(model: str):
    if "gpt" in model.lower() or "luna" in model.lower():
        from integration import openai_provider

        return openai_provider.evaluate_pdf
    return gemini_evaluate


def key_ready(model: str) -> bool:
    """True when the key for this model's provider is set. The key itself is never read out."""
    var = "OPENAI_API_KEY" if ("gpt" in model.lower() or "luna" in model.lower()) else "GEMINI_API_KEY"
    return bool(os.environ.get(var))


# ---------- choosing rows and estimating the cost ----------
def pick_rows(assignments: list[int], per_assignment: int | None) -> list[SourceRow]:
    t = table()
    if t is None:
        return []
    out, count = [], Counter()
    for r in t.rows:
        a = assignment_number(r.get(C.SUBMISSION_NAME))
        if a not in assignments or a not in available_assignments() or not _evaluable(r):
            continue
        if per_assignment and count[a] >= per_assignment:
            continue
        count[a] += 1
        out.append(r)
    return out


def estimate(rows: list[SourceRow], models: list[str], force: bool) -> list[dict]:
    """Rough cost per model: rows not yet evaluated × the average tokens of that model's earlier evaluations."""
    prices = pricing()
    keys = [submission_key(r).digest for r in rows]
    other = next((store.average_usage(m) for m in store.models() if store.average_usage(m)), None)
    out = []
    for m in models:
        todo = len(keys) if force else len([k for k in keys if k not in store.evaluated_keys(m, PROMPT_VERSION)])
        avg = store.average_usage(m)
        basis = "this model's earlier runs" if avg else ("another model's token use (rough)" if other else "")
        avg = avg or other
        item = {"model": m, "short": short_model(m), "todo": todo, "reused": len(keys) - todo, "basis": basis,
                "has_key": key_ready(m), "priced": m in prices.models, "inr": None, "minutes": None}
        if avg and m in prices.models:
            usd = todo * prices.usd(m, int(avg[0]), int(avg[1]))
            item["inr"] = round(usd * prices.usd_to_inr, 1)
        if avg:
            item["minutes"] = round(todo * avg[2] / 60, 1)
        out.append(item)
    return out
