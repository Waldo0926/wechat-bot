"""python -m wxbot {login,run,ask,teach,propose-update,mamo-add,mamo-sync,mamo-sync-api,status,backup,purge,export-qa,import-qa,qa-diff,
index,search,eval,eval-generate,label-export,label-import,misses-export,misses-summary,eval-diff,
real-export,real-import}"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
import time
from collections import Counter
from pathlib import Path

import aiohttp

from . import bot, chunks, config, embed, hub, mamo, rerank
from .brain import Brain
from .kb import KB


async def _ask(question: str, use_rag: bool) -> None:
    from . import rag
    kb = KB(config.DB_FILE)
    async with aiohttp.ClientSession() as http:
        await hub.guides.load_now(http)
        brain = Brain(kb, http, set(), rag.make(kb, http, force=use_rag))
        if use_rag and brain.rag is None:
            print("(RAG is not available: see the warning above)")
        if brain.rag is not None:
            # As the bot does at start-up: building the word index of 11 000 passages takes longer than the
            # search may wait, so without this the first (and only) question here always timed out.
            await brain.rag.warm()
        reply, route, detail = await brain.answer(question)
    print(f"[{route} {detail}]\n{reply or '(miss -> 转给 Waldo)'}")


async def _coverage(path: str | None, use_rag: bool) -> None:
    from . import coverage, rag
    kb = KB(config.DB_FILE)
    async with aiohttp.ClientSession() as http:
        await hub.guides.load_now(http)
        brain = Brain(kb, http, set(), rag.make(kb, http, force=use_rag) if use_rag else None)
        if brain.rag is not None:
            await brain.rag.warm()
        print(await coverage.report(brain, Path(path) if path else coverage.QUESTIONS))


async def _mamo(args: argparse.Namespace) -> None:
    kb = KB(config.DB_FILE)
    async with aiohttp.ClientSession() as http:
        if args.cmd == "mamo-sync":
            if config.HUB_FILES_URL:
                fetched = await mamo.fetch_hub_files(http, config.HUB_FILES_URL, config.DATA)
                print(f"fetched from {config.HUB_FILES_URL}: {', '.join(fetched) or 'no change'}")
            changed, total = await mamo.sync_from_hub(http, kb, config.MAMO_TS)
            print(f"mamo.ts lists {total} posts; {changed} new or changed")
            if chunks.built(kb):
                # The same 6-hour timer keeps the RAG index current: new posts, Hub pages, taught Q&A.
                print(f"index: {await chunks.build(kb, http, embed.load())}")
        elif args.cmd == "mamo-sync-api":
            print(f"synced {await mamo.sync_official(http, kb)} articles")
        else:
            for url in args.urls:
                try:
                    art_id, title = await mamo.add_by_url(http, kb, url)
                    print(f"#{art_id} {title}")
                except Exception as exc:
                    print(f"FAILED {url}: {exc}")


async def _index(full: bool, hub_too: bool) -> None:
    kb = KB(config.DB_FILE)
    sources = chunks.SOURCES if hub_too else ("qa", "article", "tools_docs")
    async with aiohttp.ClientSession() as http:
        report = await chunks.build(kb, http, embed.load(), sources=sources, full=full)
    for k, v in report.items():
        print(f"{k}: {v}")


def _search(question: str, limit: int) -> None:
    from .retrieve import Retriever
    kb = KB(config.DB_FILE)
    if not chunks.built(kb):
        print("the index is empty: run `python -m wxbot index` first")
        return
    for i, h in enumerate(Retriever(kb, embed.load(), rerank.load()).search(question, limit=limit), 1):
        lex = f"{h.lex:.2f}" if h.lex is not None else "-"
        cos = f"{h.cos:.2f}" if h.cos is not None else "-"
        rr = f" rr {h.rerank:.2f}" if h.rerank is not None else ""     # only when a reranker answered
        print(f"{i}. [{h.source} {h.ref_id}] rrf {h.score:.4f} lex {lex} cos {cos}{rr}  {h.title}\n   {h.url or ''}\n"
              f"   {h.text[:120].replace(chr(10), ' ')}")


def _status() -> None:
    kb = KB(config.DB_FILE)
    acct = json.loads(config.ACCOUNT_FILE.read_text()) if config.ACCOUNT_FILE.exists() else {}
    last = kb.kv_get("last_poll")
    print(json.dumps({
        "logged_in": bool(acct), "bot": acct.get("account_id"), "logged_in_at": acct.get("logged_in_at"),
        "last_poll_age_s": int(time.time() - int(last)) if last else None,
        "session_expired": kb.kv_get("session_expired") or None,
        "group_events_seen": int(kb.kv_get("group_events", "0")),
        "qa": kb.count("qa"), "articles": kb.count("article"), "contacts": kb.count("contact"),
        "pending": len(kb.open_pending(999)),
    }, ensure_ascii=False, indent=1))


def _qa_diff(files: list[str]) -> None:
    """The files in qa/ and the live bot are both taught, so either can be ahead. Read only."""
    items = [it for f in files for it in json.loads(Path(f).read_text(encoding="utf-8"))]
    diff = KB(config.DB_FILE).diff_qa(items)
    newer = {qa_id for qa_id, _ in diff["live_newer"]}
    print(f"{len(diff['differs'])} pairs answer differently from the files"
          f" ({len(newer)} of them changed on the bot since the last import):")
    for qa_id, first in diff["differs"]:
        print(f"  #{qa_id} {'changed on the bot' if qa_id in newer else 'only the file changed'}  {first}")
    print(f"{len(diff['live_only'])} pairs taught on the bot are in none of these files:")
    for qa_id, first in diff["live_only"]:
        print(f"  #{qa_id} {first}")


def _backup(directory: Path, keep: int) -> None:
    """kb-YYYYmmdd-HHMMSS.sqlite in directory, keeping the newest `keep` (issue #1)."""
    dest = directory / time.strftime("kb-%Y%m%d-%H%M%S.sqlite")
    KB(config.DB_FILE).backup(dest)
    old = sorted(directory.glob("kb-*.sqlite"))[:-keep] if keep > 0 else []
    for f in old:
        f.unlink()
    print(f"backed up to {dest} ({dest.stat().st_size} bytes); removed {len(old)} old")


def _propose_update(
    kb: KB,
    *,
    qa_id: int,
    reason: str,
    answer: str,
    url: str | None = None,
    mark_shown: bool = False,
) -> dict[str, object]:
    """Queue an owner-reviewable update_qa proposal with byte-cap and conflict guards."""
    row = kb.get_qa(qa_id)
    if not row:
        return {"status": "missing", "qa_id": qa_id, "proposal_id": None}
    clean_answer = answer.strip()
    clean_reason = reason.strip() or f"建议更新 #{qa_id}"
    if not clean_answer or clean_answer == row["answer"].strip():
        return {"status": "unchanged", "qa_id": qa_id, "proposal_id": None}
    nbytes = len(clean_answer.encode("utf-8"))
    if nbytes > config.REPLY_BYTES:
        return {"status": "too_long", "qa_id": qa_id, "proposal_id": None, "bytes": nbytes}
    main_q = (kb.phrases(qa_id) or [""])[0]
    if kb.check_qa_conflict(main_q, clean_answer, exclude_id=qa_id)["kind"] == "duplicate_answer":
        return {"status": "duplicate", "qa_id": qa_id, "proposal_id": None}
    final_url = url.strip() if isinstance(url, str) and url.strip() else row["url"]
    pid = kb.add_proposal("update_qa", qa_id, clean_reason, answer=clean_answer, url=final_url)
    if pid is None:
        return {"status": "duplicate", "qa_id": qa_id, "proposal_id": None}
    if mark_shown:
        kb.kv_set(f"crosscheck_prop_shown.{pid}", "1")
    return {"status": "queued", "qa_id": qa_id, "proposal_id": pid}


def _slug(name: str) -> str:
    return re.sub(r"[^\w.]+", "-", name).strip("-")


def evaluate_questions() -> list[dict]:
    from . import evaluate
    return evaluate.load_questions()


def _study(args: argparse.Namespace) -> None:
    from . import study
    store = config.DATA / "eval" / "results.json"
    if args.cmd == "label-export":
        out = Path(args.out or config.DATA / "study" / f"labels-{_slug(args.run)}.csv")
        n = study.export_labels(study.load_results(store), args.run, out)
        print(f"{n} answers to mark: {out}\nfill in the 人工打分 column with 1 or 0, then: label-import {out}")
    elif args.cmd == "label-import":
        changed, skipped = study.import_labels(Path(args.file))
        print(f"{changed} marks added or changed in eval/labels.jsonl, {skipped} rows left blank"
              "\nrun eval again (or any eval run) to see the judge's agreement in the report")
    elif args.cmd == "misses-export":
        n = study.export_misses(KB(config.DB_FILE), args.days, Path(args.out))
        print(f"{n} distinct questions from the last {args.days:g} days: {args.out}")
    elif args.cmd == "misses-summary":
        print(study.summarise_misses(Path(args.file)))
    elif args.cmd == "real-export":
        skip = [q["question"] for q in evaluate_questions()]
        held: Counter = Counter()
        n, found = study.export_real(KB(config.DB_FILE), Path(args.out), args.n, args.seed, skip, held)
        print(f"{n} of {found} distinct real questions: {args.out}")
        if held:
            print(f"left out as small talk or noise ({sum(held.values())}): "
                  + ", ".join(f"{k} {v}" for k, v in held.most_common()))
        print(f"fill in the 能答吗 column (1, 0, or x for not a question), the links and the points, "
              f"then: real-import {args.out}")
    elif args.cmd == "research-export":
        out = Path(args.out or config.DATA / "research" / time.strftime("%Y%m%d"))
        counts = study.export_research(KB(config.DB_FILE), out)
        print(f"{out}: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
        if not config.RESEARCH_SALT:
            print("WXBOT_RESEARCH_SALT is not set, so questions.jsonl only has what was archived while it was")
    elif args.cmd == "real-import":
        written, blank, problems, not_q = study.import_real(Path(args.file), Path(args.out))
        print(f"{written} questions written to {args.out}, {blank} rows left blank, {not_q} marked x (not a question)")
        for p in problems:
            print("  " + p)
        print(f"then: eval --mode rag --judge --questions {args.out}")
    elif args.cmd == "eval-diff":
        text = study.diff_runs(study.load_results(store), args.a, args.b)
        out = Path(args.out or config.DATA / "eval" / f"diff-{_slug(args.a)}-vs-{_slug(args.b)}.md")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(text.split("## ")[0] + f"\nfull list: {out}")
    elif args.cmd == "blind-export":
        out = Path(args.out or config.DATA / "study" / "blind-sheet.csv")
        key_path = Path(args.key or out.with_suffix(".key.json"))
        from . import evaluate
        qs = evaluate_questions() if not args.questions else evaluate.load_questions(Path(args.questions))
        n = study.export_blind(
            study.load_results(store),
            args.runs,
            out,
            key_path,
            questions=qs,
            seed=args.seed,
            sample=args.sample,
            include_unanswerable=args.include_unanswerable,
        )
        print(f"{n} blinded answers: {out}\nkey (keep hidden until done): {key_path}")
    elif args.cmd == "blind-import":
        res = study.import_blind(Path(args.file), Path(args.key), rater=args.rater)
        print(f"{res['added_or_changed']} blind marks saved to eval/labels.jsonl, {res['skipped']} skipped")
        if res["error_types"]:
            print("error types:", ", ".join(f"{k}={v}" for k, v in res["error_types"].items()))
    elif args.cmd == "judge-audit":
        print(study.judge_audit_markdown(study.load_results(store), args.run))
    elif args.cmd == "eval-ablate":
        print(study.ablation_report(study.load_results(store), args.base, args.runs))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("aiohttp").setLevel(logging.WARNING)
    p = argparse.ArgumentParser(prog="wxbot")
    sub = p.add_subparsers(dest="cmd", required=True)
    lg = sub.add_parser("login")
    lg.add_argument("--png", default=str(config.DATA / "login-qr.png"))
    sub.add_parser("run")
    a = sub.add_parser("ask")
    a.add_argument("question")
    a.add_argument("--rag", action="store_true", help="also try the RAG answer, even with WXBOT_RAG=0")
    cv = sub.add_parser("coverage", help="ask every question in eval/common-questions.txt and list the gaps")
    cv.add_argument("--file", help="another list, one question per line")
    cv.add_argument("--rag", action="store_true", help="also try the RAG answer (slower, uses the free quota)")
    t = sub.add_parser("teach")
    t.add_argument("question")
    t.add_argument("answer")
    t.add_argument("--url")
    pu = sub.add_parser("propose-update", help="queue an owner-reviewable update_qa proposal")
    pu.add_argument("--json-stdin", action="store_true", help="read {qa_id, reason, answer, url} JSON from stdin")
    pu.add_argument("--qa-id", type=int)
    pu.add_argument("--reason", default="")
    pu.add_argument("--answer", default="")
    pu.add_argument("--url", default=None)
    pu.add_argument("--mark-shown", action="store_true", help="suppress duplicate appearance in the 22:00 digest")
    ma = sub.add_parser("mamo-add")
    ma.add_argument("urls", nargs="+")
    sub.add_parser("mamo-sync")
    sub.add_parser("mamo-sync-api")
    sub.add_parser("status")
    bk = sub.add_parser("backup")
    bk.add_argument("--dir", default=str(config.DATA / "backups"))
    bk.add_argument("--keep", type=int, default=14)
    bc = sub.add_parser("backup-check", help="verify the newest SQLite backup is readable and fresh")
    bc.add_argument("--dir", default=str(config.DATA / "backups"))
    bc.add_argument("--max-age-hours", type=float, default=36.0)
    bc.add_argument("--notify", action="store_true", help="send an owner alert on failure (24h cooldown)")
    bc.add_argument("--state-dir", default=None, help="directory for alert cooldown stamps")
    bc.add_argument("--json", action="store_true", dest="as_json")
    bd = sub.add_parser("backup-drill", help="restore a backup into a temporary copy and verify tables/rows")
    bd.add_argument("--dir", default=str(config.DATA / "backups"))
    bd.add_argument("--file", default=None, help="specific kb-*.sqlite backup file (default: newest in --dir)")
    bd.add_argument("--min-tables", type=int, default=7)
    bd.add_argument("--min-rows", action="append", default=[], metavar="TABLE=COUNT")
    bd.add_argument("--notify", action="store_true", help="send an owner alert on failure (24h cooldown)")
    bd.add_argument("--state-dir", default=None, help="directory for alert cooldown stamps")
    bd.add_argument("--json", action="store_true", dest="as_json")
    sub.add_parser("purge", help="delete questions and replies past WXBOT_LOG_DAYS now (the bot also does it daily)")
    sub.add_parser("export-qa")
    im = sub.add_parser("import-qa")
    im.add_argument("file")
    im.add_argument("--replace", action="store_true", help="give pairs with the same first phrasing the file's answer")
    im.add_argument("--force", action="store_true",
                    help="with --replace, also replace pairs changed on the bot since the last import")
    qd = sub.add_parser("qa-diff", help="compare Q&A files with the live bot without changing anything")
    qd.add_argument("files", nargs="+")
    qr = sub.add_parser("qa-reviews", help="list Q&A items due for review or missing a review_after date")
    qr.add_argument("--files", nargs="+", default=None, help="Q&A JSON files to inspect (default: qa/*.json)")
    qr.add_argument("--db", action="store_true", help="inspect kb.sqlite instead of qa/*.json files")
    qr.add_argument("--as-of", default=None, help="reference date YYYY-MM-DD (default: today UTC)")
    qr.add_argument("--all", action="store_true", dest="include_upcoming", help="also list upcoming entries")
    qr.add_argument("--json", action="store_true", dest="as_json", help="print machine-readable JSON")
    ix = sub.add_parser("index", help="build or update the chunk index for the RAG mode")
    ix.add_argument("--full", action="store_true", help="fetch every Monash Hub page again, not only changed ones")
    ix.add_argument("--no-hub", action="store_true", help="only taught Q&A and articles")
    se = sub.add_parser("search", help="show the top chunks the RAG mode would read for a question")
    se.add_argument("question")
    se.add_argument("--limit", type=int, default=5)
    ev = sub.add_parser("eval", help="score the rules or the RAG answer on eval/questions.jsonl")
    ev.add_argument("--mode", choices=["rule", "rag"], default="rule")
    ev.add_argument("--model", help="chat model for --mode rag (default WXBOT_LLM_MODEL)")
    ev.add_argument("--name", help="name of this run in the report (default: mode and model)")
    ev.add_argument("--judge", action="store_true", help="mark answers 0/1 with the judge model (WXBOT_JUDGE_*)")
    ev.add_argument("--gap", type=float, default=0.0,
                    help="seconds to wait after each model call (free tiers limit tokens per minute; Groq: 15)")
    ev.add_argument("--questions", default=None, help="question file (default eval/questions.jsonl)")
    ev.add_argument("--variants", action="store_true",
                    help="also ask every answerable question reworded (wxbot/metamorphic.py)")
    ev.add_argument("--web", action="store_true",
                    help="also use the web search and AI life layers when they are configured (off by default)")
    ev.add_argument("--baseline", action="store_true",
                    help="no rules, no model: reply with the top retrieved link only, as a floor to compare with")
    ev.add_argument("--out", default=str(config.DATA / "eval" / "EVAL.md"),
                    help="report file; copy it to docs/EVAL.md in the repository")
    ev.add_argument("--sample", type=int, default=None,
                    help="only a fixed random N of the questions, the same N for every run (a model run on the "
                         "free tier gets about 80 a day)")
    ev.add_argument("--fresh", action="store_true",
                    help="start over instead of going on from where a run of this name stopped")
    from . import evaluate as _ev
    ev.add_argument("--ablate", choices=_ev.ABLATIONS, default="full",
                    help="controlled single-factor ablation preset (default: full)")
    ej = sub.add_parser("eval-judge", help="re-score an existing eval run with another (cross-family) judge model")
    ej.add_argument("run", help="run name in data/eval/results.json")
    ej.add_argument("--judge-model", required=True)
    ej.add_argument("--judge-name", default=None)
    ej.add_argument("--judge-base", default=None)
    ej.add_argument("--judge-key", default=None)
    ej.add_argument("--aggregate", choices=["majority"], default=None)
    ej.add_argument("--gap", type=float, default=0.0)
    ej.add_argument("--questions", default=None)
    ej.add_argument("--out", default=str(config.DATA / "eval" / "EVAL.md"))
    be = sub.add_parser("blind-export", help="export 1+ runs as a shuffled blind grading CSV + sealed key JSON")
    be.add_argument("runs", nargs="+")
    be.add_argument("--out", default=None)
    be.add_argument("--key", default=None)
    be.add_argument("--questions", default=None)
    be.add_argument("--seed", type=int, default=20261216)
    be.add_argument("--sample", type=int, default=None)
    be.add_argument("--include-unanswerable", action="store_true")
    bi = sub.add_parser("blind-import", help="unblind a graded CSV into eval/labels.jsonl")
    bi.add_argument("file")
    bi.add_argument("--key", required=True)
    bi.add_argument("--rater", default="owner")
    ja = sub.add_parser("judge-audit", help="report multi-judge agreement, same-family warning, and human bias calibration")
    ja.add_argument("run")
    ea = sub.add_parser("eval-ablate", help="print a paired ablation comparison table with McNemar exact p-values")
    ea.add_argument("base")
    ea.add_argument("runs", nargs="+")
    eg = sub.add_parser("eval-generate", help="write eval questions from the knowledge base and official pages")
    eg.add_argument("--model", default=None, help="model that writes them (default openai/gpt-oss-120b)")
    eg.add_argument("--unanswerable", type=int, default=120, help="questions the bot should forward")
    eg.add_argument("--out", default=str(config.DATA / "eval" / "questions-big.jsonl"))
    le = sub.add_parser("label-export", help="write an eval run as a spreadsheet to mark by hand")
    le.add_argument("run", help="the run's name in the report, e.g. \"rag qwen/qwen3.8-27b\"")
    le.add_argument("--out", default=None, help="CSV file (default data/study/labels-<run>.csv)")
    li = sub.add_parser("label-import", help="add the hand marks of an exported spreadsheet to eval/labels.jsonl")
    li.add_argument("file")
    me = sub.add_parser("misses-export", help="questions the bot failed on, grouped, with a guess at why (no user ids)")
    me.add_argument("--days", type=float, default=90)
    me.add_argument("--out", default=str(config.DATA / "study" / "misses.csv"))
    ms = sub.add_parser("misses-summary", help="count a misses CSV by symptom and cause")
    ms.add_argument("file")
    re_ = sub.add_parser("real-export", help="sample real questions from the log as a sheet to label by hand")
    re_.add_argument("--n", type=int, default=150, help="rows to sample; 0 writes every real question, oldest first")
    re_.add_argument("--seed", type=int, default=20261215)
    re_.add_argument("--out", default=str(config.DATA / "eval" / "real-candidates.csv"))
    rx = sub.add_parser("research-export", help="write the research log and knowledge base history as JSON lines")
    rx.add_argument("--out", help="folder (default data/research/<today>)")
    ri = sub.add_parser("real-import", help="turn the labelled sheet into an eval question file")
    ri.add_argument("file")
    ri.add_argument("--out", default=str(config.DATA / "eval" / "questions-real.jsonl"))
    ed = sub.add_parser("eval-diff", help="compare two eval runs question by question")
    ed.add_argument("a")
    ed.add_argument("b")
    ed.add_argument("--out", default=None, help="Markdown file (default data/eval/diff-<a>-vs-<b>.md)")
    args = p.parse_args()

    if args.cmd == "login":
        asyncio.run(bot.login(Path(args.png)))
    elif args.cmd == "run":
        asyncio.run(bot.run())
    elif args.cmd == "ask":
        asyncio.run(_ask(args.question, args.rag))
    elif args.cmd == "coverage":
        asyncio.run(_coverage(args.file, args.rag))
    elif args.cmd == "teach":
        print(f"#{KB(config.DB_FILE).add_qa(args.question, args.answer, args.url)}")
    elif args.cmd == "propose-update":
        if args.json_stdin:
            payload = json.loads(sys.stdin.read() or "{}")
            qa_id = int(payload["qa_id"])
            reason = str(payload.get("reason", ""))
            answer = str(payload.get("answer", ""))
            url = payload.get("url")
        else:
            if args.qa_id is None:
                p.error("--qa-id or --json-stdin is required")
            qa_id, reason, answer, url = args.qa_id, args.reason, args.answer, args.url
        res = _propose_update(
            KB(config.DB_FILE),
            qa_id=qa_id,
            reason=reason,
            answer=answer,
            url=url,
            mark_shown=args.mark_shown,
        )
        print(json.dumps(res, ensure_ascii=False))
    elif args.cmd in ("mamo-add", "mamo-sync", "mamo-sync-api"):
        asyncio.run(_mamo(args))
    elif args.cmd == "status":
        _status()
    elif args.cmd == "backup":
        _backup(Path(args.dir), args.keep)
    elif args.cmd == "backup-check":
        from . import backup_check

        freshness = backup_check.check_backup_freshness(Path(args.dir), max_age_hours=args.max_age_hours)
        if args.as_json:
            print(json.dumps(freshness.as_dict(), ensure_ascii=False))
        elif freshness.ok:
            print(
                f"OK: {freshness.latest_file} ({freshness.size_bytes} bytes, "
                f"{freshness.age_hours:.1f}h old <= {freshness.max_age_hours:.1f}h)"
            )
        else:
            print(f"FAIL: {freshness.reason}", file=sys.stderr)
        if not freshness.ok:
            if args.notify:
                state_dir = Path(args.state_dir) if args.state_dir else None
                backup_check.notify_backup_failure(
                    "backup-check", freshness.reason or "backup check failed", state_dir=state_dir
                )
            raise SystemExit(1)
    elif args.cmd == "backup-drill":
        from . import backup_check

        state_dir = Path(args.state_dir) if args.state_dir else None
        target = Path(args.file) if args.file else backup_check.latest_backup(Path(args.dir))
        if target is None:
            msg = f"no backup files found in {args.dir}"
            print(f"FAIL: {msg}", file=sys.stderr)
            if args.notify:
                backup_check.notify_backup_failure("backup-drill", msg, state_dir=state_dir)
            raise SystemExit(1)
        drill = backup_check.run_restore_drill(
            target,
            min_tables=args.min_tables,
            min_rows=backup_check.parse_min_rows(args.min_rows),
        )
        if args.as_json:
            print(json.dumps(drill.as_dict(), ensure_ascii=False))
        elif drill.ok:
            counts = ", ".join(f"{k}={v}" for k, v in sorted(drill.row_counts.items()))
            print(f"OK: {drill.backup_file} ({drill.table_count} tables; {counts})")
        else:
            print(f"FAIL: {drill.backup_file}: {'; '.join(drill.errors)}", file=sys.stderr)
        if not drill.ok:
            if args.notify:
                backup_check.notify_backup_failure(
                    "backup-drill",
                    f"{drill.backup_file}: {'; '.join(drill.errors)}",
                    state_dir=state_dir,
                )
            raise SystemExit(1)
    elif args.cmd == "purge":
        removed = KB(config.DB_FILE).purge(config.LOG_DAYS, config.OUTBOX_DAYS)
        print(f"removed {removed} (keeping {config.LOG_DAYS:g} days)")
    elif args.cmd == "export-qa":
        print(json.dumps(KB(config.DB_FILE).export_qa(), ensure_ascii=False, indent=1))
    elif args.cmd == "import-qa":
        items = json.loads(Path(args.file).read_text(encoding="utf-8"))
        kb = KB(config.DB_FILE)
        kept: list[tuple[int, str]] = []
        added, phrases, replaced = kb.import_qa(items, replace=args.replace, force=args.force, kept=kept)
        print(f"added {added} of {len(items)}, {phrases} new phrasings for pairs already there"
              + (f", {replaced} answers replaced" if args.replace else ""))
        if kept:
            # The bot was taught these by chat after the last import, so the file may be the older side.
            print(f"kept {len(kept)} answers changed on the bot since the last import (see qa-diff; "
                  "export-qa them into the file, or run again with --force to take the file's):")
            for qa_id, first in kept:
                print(f"  #{qa_id} {first}")
        if chunks.built(kb):
            used = chunks.index_model(kb)
            embedder = None
            if used and used != config.EMBED_MODEL:
                # Run without the service's .env, this would make every vector again with the default model and
                # leave the live bot, which asks with the other one, on word matches (2026-12-24).
                print(f"index: made with {used}, but this command has {config.EMBED_MODEL or 'off'}; vectors left "
                      "for the next mamo-sync. Use deploy/cli.sh, which loads .env.")
            else:
                embedder = embed.load()
            print(f"index: {asyncio.run(chunks.build(kb, None, embedder, sources=('qa',)))['qa']}")
    elif args.cmd == "qa-diff":
        _qa_diff(args.files)
    elif args.cmd == "qa-reviews":
        import datetime
        from . import qa_reviews

        as_of = args.as_of or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
        if args.db:
            entries = qa_reviews.collect_db_reviews(KB(config.DB_FILE), as_of=as_of)
        else:
            files = [Path(f) for f in args.files] if args.files else sorted((Path(__file__).resolve().parent.parent / "qa").glob("*.json"))
            entries = qa_reviews.collect_file_reviews(files, as_of=as_of)
        summary = qa_reviews.summarise_reviews(entries, as_of=as_of)
        if args.as_json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            print(qa_reviews.format_report(summary, include_upcoming=args.include_upcoming))
    elif args.cmd == "index":
        asyncio.run(_index(args.full, not args.no_hub))
    elif args.cmd == "search":
        _search(args.question, args.limit)
    elif args.cmd in ("label-export", "label-import", "misses-export", "misses-summary", "eval-diff",
                      "real-export", "real-import", "research-export", "blind-export", "blind-import", "judge-audit", "eval-ablate"):
        _study(args)
    elif args.cmd == "eval-judge":
        from . import evaluate
        store = config.DATA / "eval" / "results.json"
        results = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
        qs = evaluate.load_questions(Path(args.questions)) if args.questions else evaluate.load_questions()

        async def _rejudge() -> dict:
            async with aiohttp.ClientSession() as http:
                return await evaluate.rejudge_run(
                    results,
                    args.run,
                    http,
                    qs,
                    judge_model=args.judge_model,
                    judge_name=args.judge_name,
                    judge_base=args.judge_base,
                    judge_key=args.judge_key,
                    aggregate=args.aggregate,
                    gap=args.gap,
                )

        summary_info = asyncio.run(_rejudge())
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(evaluate.report(results, len(qs), evaluate.question_label(Path(args.questions) if args.questions else evaluate.QUESTIONS)), encoding="utf-8")
        print(f"rejudged {summary_info['run']} with {summary_info['judge']}: {summary_info['scored']} scored\nreport: {out}")
    elif args.cmd == "eval-generate":
        from . import evalgen
        progress = config.DATA / "eval" / "progress" / "generate.jsonl"
        count = asyncio.run(evalgen.main(progress, Path(args.out), args.model or evalgen.MODEL, args.unanswerable))
        print(", ".join(f"{k} {v}" for k, v in count.items()) + f"\nquestions: {args.out}")
    elif args.cmd == "eval":
        from . import evaluate
        model = args.model or (config.LLM_MODEL if args.mode == "rag" else None)
        name = args.name or ("baseline top1" if args.baseline else f"rag {model}" if args.mode == "rag" else "rule")
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        qs_path = Path(args.questions) if args.questions else evaluate.QUESTIONS
        s = asyncio.run(evaluate.main(name, args.mode == "rag", model, args.judge, out, qs_path, args.gap,
                                      variants=args.variants, baseline=args.baseline, web=args.web,
                                      fresh=args.fresh, sample=args.sample, ablation=args.ablate))
        print(f"{name}: " + ", ".join(f"{k} {v}" for k, v in s.items()) + f"\nreport: {out}")


if __name__ == "__main__":
    main()
