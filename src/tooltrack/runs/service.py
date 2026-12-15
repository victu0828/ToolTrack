"""Run 貨模組的規則、查詢與時間計算。只算時間，不做良率分析。

  跑貨時間     = end_time − start_time
  重測等待時間 = retest_start − 上一段的結束時間
                 （第一次重測：跑貨的 end_time；之後：上一次重測的 retest_end）
  重測時間     = retest_end − retest_start
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import timeutil
from ..core.errors import ValidationError
from ..core.i18n import tr
from ..core.models import Tool
from .models import Retest, Run


# ---------------------------------------------------------------- 時間計算

def run_seconds(start_time: str, end_time: Optional[str]) -> Optional[int]:
    if not end_time:
        return None
    return timeutil.seconds_between(start_time, end_time)


def retest_metrics(run_end: Optional[str], retests: list) -> list[dict]:
    """每次重測的等待時間與重測時間。retests 需依開始時間排序。"""
    result = []
    previous_end = run_end
    for retest in retests:
        wait = timeutil.seconds_between(previous_end, retest.retest_start) if previous_end else None
        duration = (timeutil.seconds_between(retest.retest_start, retest.retest_end)
                    if retest.retest_end else None)
        result.append({"wait_seconds": wait, "retest_seconds": duration})
        previous_end = retest.retest_end or previous_end
    return result


# ---------------------------------------------------------------- 跑貨紀錄

def _clean_run(session: Session, wafer_id: str, tool_id: Optional[str], start_time: str,
               end_time: Optional[str], run_date: Optional[str], fail_die: int, tz: str) -> dict:
    wafer_id = (wafer_id or "").strip()
    if not wafer_id:
        raise ValidationError(tr("請填寫 Wafer ID"))
    if not tool_id or session.get(Tool, tool_id) is None:
        raise ValidationError(tr("請選擇機台"))
    if not start_time:
        raise ValidationError(tr("請填寫開始時間"))
    start_time = timeutil.normalize_iso(start_time)
    end_time = timeutil.normalize_iso(end_time) if end_time else None
    if end_time and end_time < start_time:
        raise ValidationError(tr("結束時間不可早於開始時間"))
    if run_date:
        try:
            run_date = datetime.strptime(run_date.strip(), "%Y-%m-%d").strftime("%Y-%m-%d")
        except ValueError as exc:
            raise ValidationError(tr("日期格式錯誤")) from exc
    else:
        run_date = timeutil.local_date_of(start_time, tz)
    try:
        fail_die = int(fail_die or 0)
    except (TypeError, ValueError) as exc:
        raise ValidationError(tr("Fail die 必須是數字")) from exc
    if fail_die < 0:
        raise ValidationError(tr("Fail die 不可為負數"))
    return {"wafer_id": wafer_id, "tool_id": tool_id, "start_time": start_time, "end_time": end_time,
            "run_date": run_date, "fail_die": fail_die}


def create_run(session: Session, *, wafer_id: str, tool_id: str, start_time: str,
               end_time: Optional[str] = None, run_date: Optional[str] = None, fail_die: int = 0,
               issue_id: Optional[int] = None, note: str = "", tz: str = "Asia/Taipei",
               now: Optional[str] = None) -> Run:
    """run_date 留空時，依開始時間在 tz 時區的日期自動帶入。"""
    data = _clean_run(session, wafer_id, tool_id, start_time, end_time, run_date, fail_die, tz)
    run = Run(**data, issue_id=issue_id, note=(note or "").strip(), updated_at=now or timeutil.now_iso())
    session.add(run)
    session.flush()
    return run


def get_run(session: Session, run_id: int) -> Run:
    run = session.get(Run, run_id)
    if run is None:
        raise ValidationError(tr("找不到這筆跑貨紀錄"))
    return run


def update_run(session: Session, run_id: int, *, wafer_id: str, tool_id: str, start_time: str,
               end_time: Optional[str] = None, run_date: Optional[str] = None, fail_die: int = 0,
               issue_id: Optional[int] = None, note: str = "", tz: str = "Asia/Taipei",
               now: Optional[str] = None) -> Run:
    run = get_run(session, run_id)
    data = _clean_run(session, wafer_id, tool_id, start_time, end_time, run_date, fail_die, tz)
    first = run.retests[0] if run.retests else None
    if first and data["end_time"] and first.retest_start < data["end_time"]:
        raise ValidationError(tr("結束時間不可晚於第一次重測的開始時間"))
    for key, value in data.items():
        setattr(run, key, value)
    run.issue_id = issue_id
    run.note = (note or "").strip()
    run.updated_at = now or timeutil.now_iso()
    session.flush()
    return run


def link_issue(session: Session, run_id: int, issue_id: Optional[int], now: Optional[str] = None) -> Run:
    run = get_run(session, run_id)
    run.issue_id = issue_id
    run.updated_at = now or timeutil.now_iso()
    session.flush()
    return run


def delete_run(session: Session, run_id: int) -> None:
    run = session.get(Run, run_id)
    if run is not None:
        session.delete(run)   # 重測紀錄一併刪除
        session.flush()


# ---------------------------------------------------------------- 重測紀錄

def _clean_retest(run: Run, retest_start: str, retest_end: Optional[str]) -> tuple[str, Optional[str]]:
    if not retest_start:
        raise ValidationError(tr("請填寫重測開始時間"))
    retest_start = timeutil.normalize_iso(retest_start)
    retest_end = timeutil.normalize_iso(retest_end) if retest_end else None
    if retest_start < (run.end_time or run.start_time):
        raise ValidationError(tr("重測開始時間不可早於跑貨結束時間"))
    if retest_end and retest_end < retest_start:
        raise ValidationError(tr("結束時間不可早於開始時間"))
    return retest_start, retest_end


def add_retest(session: Session, run_id: int, *, retest_start: str,
               retest_end: Optional[str] = None, note: str = "", now: Optional[str] = None) -> Retest:
    run = get_run(session, run_id)
    start, end = _clean_retest(run, retest_start, retest_end)
    retest = Retest(run_id=run.id, retest_start=start, retest_end=end, note=(note or "").strip())
    run.updated_at = now or timeutil.now_iso()        # 重測有變動，也算這片跑貨的更動
    session.add(retest)
    session.flush()
    session.refresh(run, ["retests"])
    return retest


def update_retest(session: Session, retest_id: int, *, retest_start: str,
                  retest_end: Optional[str] = None, note: str = "", now: Optional[str] = None) -> Retest:
    retest = session.get(Retest, retest_id)
    if retest is None:
        raise ValidationError(tr("找不到這筆重測紀錄"))
    start, end = _clean_retest(retest.run, retest_start, retest_end)
    retest.retest_start, retest.retest_end, retest.note = start, end, (note or "").strip()
    retest.run.updated_at = now or timeutil.now_iso()
    session.flush()
    session.refresh(retest.run, ["retests"])
    return retest


def delete_retest(session: Session, retest_id: int, now: Optional[str] = None) -> None:
    retest = session.get(Retest, retest_id)
    if retest is not None:
        run = retest.run
        run.updated_at = now or timeutil.now_iso()
        session.delete(retest)
        session.flush()
        session.refresh(run, ["retests"])


# ---------------------------------------------------------------- 查詢

def run_rows(session: Session, *, tool_id: Optional[str] = None, date_from: Optional[str] = None,
             date_to: Optional[str] = None, keyword: str = "") -> list[dict]:
    """跑貨清單，新的在前。date_from / date_to 是 run_date 的範圍（皆含）。"""
    stmt = select(Run).order_by(Run.start_time.desc(), Run.id.desc())
    if tool_id:
        stmt = stmt.where(Run.tool_id == tool_id)
    if date_from:
        stmt = stmt.where(Run.run_date >= date_from)
    if date_to:
        stmt = stmt.where(Run.run_date <= date_to)
    keyword = (keyword or "").strip().lower()
    rows = []
    for run in session.scalars(stmt):
        if keyword and keyword not in f"{run.wafer_id} {run.note or ''}".lower():
            continue
        metrics = retest_metrics(run.end_time, run.retests)
        durations = [m["retest_seconds"] for m in metrics if m["retest_seconds"] is not None]
        rows.append({
            "id": run.id, "wafer_id": run.wafer_id, "tool_id": run.tool_id or "",
            "run_date": run.run_date, "start_time": run.start_time, "end_time": run.end_time,
            "run_seconds": run_seconds(run.start_time, run.end_time),
            "fail_die": run.fail_die, "retest_count": len(run.retests),
            "retest_total_seconds": sum(durations) if durations else None,
            "issue_id": run.issue_id, "note": run.note or "",
            # 舊資料沒有記更動時間，用結束或開始時間代替
            "updated_at": run.updated_at or run.end_time or run.start_time,
        })
    return rows


def retest_rows(session: Session, run_id: int) -> list[dict]:
    run = get_run(session, run_id)
    metrics = retest_metrics(run.end_time, run.retests)
    return [{
        "id": retest.id, "index": index + 1, "retest_start": retest.retest_start,
        "retest_end": retest.retest_end, "note": retest.note or "", **metrics[index],
    } for index, retest in enumerate(run.retests)]
