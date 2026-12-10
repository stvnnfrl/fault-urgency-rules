"""Morning fault queue.  Run from the project root:  streamlit run app.py

data/acceptance/*.csv   acceptance test file(s)
data/overnight/*.csv    new morning batches
Each CSV gets its own results folder: data/<queue>/results/<csv name>/
"""

import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

import book
from urgency_model import SAFETY_CODES, UrgencyRecord

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
RANK = {"UNCLASSIFIED": -1, "safety_urgent": 0, "soon": 1, "routine": 2}
BOOKING_COLS = ["message_id", "received_at", "slot_id", "slot_date",
                "slot_start_time", "bay_id", "status"]

# classify.py hardcodes its error file, so point it at this batch's folder.
RUN_CLASSIFY = ("import sys, classify; from pathlib import Path; "
                "classify.ERRORS_CSV = Path(sys.argv.pop(1)); sys.exit(classify.main())")


def read(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def load_messages(batch: Path, run: Path) -> pd.DataFrame:
    """Batch rows plus anything pasted into this queue."""
    frames = [f for f in (read(batch), read(run / "pasted_messages.csv")) if not f.empty]
    df = pd.concat(frames, ignore_index=True).fillna("")
    if "received_at" not in df:
        df["received_at"] = ""

    # A missing time gets "now" once, then keeps it (saved with the bookings).
    saved = read(run / "slot_results.csv")
    seen = dict(zip(saved["message_id"], saved["received_at"])) if not saved.empty else {}
    now = datetime.now().isoformat(timespec="seconds")
    df["received_at"] = [r or seen.get(m) or now
                         for m, r in zip(df["message_id"], df["received_at"])]
    return df


def classify(messages: pd.DataFrame, run: Path) -> None:
    """Run classify.py. It skips ids already in classified_messages.csv."""
    run.mkdir(parents=True, exist_ok=True)
    messages.to_csv(run / "input.csv", index=False)
    done = subprocess.run(
        [sys.executable, "-c", RUN_CLASSIFY, str(run / "classify_errors.csv"),
         "--input", str(run / "input.csv"),
         "--output", str(run / "classified_messages.csv")],
        cwd=ROOT, capture_output=True, text=True,
    )
    if done.returncode:
        st.session_state["error"] = done.stderr[-1500:]


def tags(messages: pd.DataFrame, run: Path) -> dict:
    """Read classified_messages.csv and validate every row with UrgencyRecord."""
    results = read(run / "classified_messages.csv")
    codes = dict(zip(messages["message_id"], messages["vehicle_alert_code"]))
    out = {}
    for row in results.to_dict("records"):
        if row["message_id"] not in codes:
            continue
        try:
            rec = UrgencyRecord(vehicle_alert_code=codes[row["message_id"]], **row)
            out[rec.message_id] = (rec.urgency_tag.value, rec.fix_path.value, rec.reason)
        except ValueError:
            pass  # stays UNCLASSIFIED so a person sees it
    return out


def starts(slot: dict) -> pd.Timestamp:
    return pd.to_datetime(f"{slot['slot_date']} {slot['slot_start_time']}")


def valid_booking(row: dict) -> bool:
    """Booked, and not dated before the message arrived."""
    return row.get("status") == "booked" and starts(row) >= pd.to_datetime(row["received_at"])


def taken_slots(queue: str, run: Path) -> set:
    """(slot_id, date) already used. Acceptance runs never consume real slots."""
    files = [run / "slot_results.csv"]
    if queue == "overnight":
        files += list((DATA / "overnight" / "results").glob("*/slot_results.csv"))
        files.append(DATA / "default" / "slot_results.csv")  # the 16 November batch
    taken = set()
    for f in files:
        for r in read(f).to_dict("records"):
            if r.get("status") == "booked":
                taken.add((r["slot_id"], r.get("slot_date", "")))
    return taken


def book_queue(messages: pd.DataFrame, queue: str, run: Path, slots_file: Path) -> None:
    """Book unbooked messages with book.py, most urgent and oldest first."""
    classified = tags(messages, run)
    slots = book.load_slots(slots_file)
    taken = taken_slots(queue, run)
    for slot in slots.values():
        if (slot["slot_id"], slot["slot_date"]) in taken:
            slot["state"] = "booked"

    previous = {r["message_id"]: r for r in read(run / "slot_results.csv").to_dict("records")}
    # Clear past-dated bookings saved by the earlier version.
    for mid, r in previous.items():
        if r.get("status") == "booked" and not valid_booking(r):
            previous[mid] = {"message_id": mid, "received_at": r["received_at"],
                             "status": "no_slot_available"}
    pd.DataFrame(previous.values(), columns=BOOKING_COLS).to_csv(
        run / "slot_results.csv", index=False)
    todo = [m for m in messages.to_dict("records") if m["message_id"] in classified]
    todo.sort(key=lambda m: (RANK[classified[m["message_id"]][0]],
                             pd.to_datetime(m["received_at"])))
    api_key = os.environ["OPENROUTER_API_KEY"]
    bar = st.progress(0.0, "Booking slots")
    for i, m in enumerate(todo, 1):
        mid = m["message_id"]
        if previous.get(mid, {}).get("status") != "booked":
            m["urgency_tag"], m["fix_path"] = classified[mid][:2]
            # Only offer slots that are after both the message and the present time.
            cutoff = max(pd.to_datetime(m["received_at"]), pd.Timestamp.now())
            upcoming = {k: v for k, v in slots.items() if starts(v) >= cutoff}
            candidates = book.eligible_slots(m, upcoming)
            slot = book.choose_slot(m, candidates, api_key)[0] if candidates else None
            row = {"message_id": mid, "received_at": m["received_at"],
                   "status": "booked" if slot else "no_slot_available"}
            if slot:
                slot["state"] = "booked"
                row.update({k: slot.get(k, "") for k in BOOKING_COLS[2:6]})
                time.sleep(3)  # free-model rate limit
            previous[mid] = row
            pd.DataFrame(previous.values(), columns=BOOKING_COLS).to_csv(
                run / "slot_results.csv", index=False)
        bar.progress(i / len(todo), "Booking slots")
    bar.empty()


def process(batch: Path, queue: str, run: Path, slots_file: Path) -> None:
    messages = load_messages(batch, run)
    with st.spinner("Running classify.py (free models can take several minutes)"):
        classify(messages, run)
    book_queue(messages, queue, run, slots_file)


# <-------------------------------- page ----------------------------------------->
st.set_page_config(page_title="Morning fault queue", layout="wide")
st.title("Morning fault queue")
load_dotenv(ROOT / ".env")

for name in ("acceptance", "overnight"):
    (DATA / name).mkdir(parents=True, exist_ok=True)

queue = st.sidebar.radio("Queue", ["acceptance", "overnight"])
batches = sorted((DATA / queue).glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
slot_files = sorted((DATA / "slots").glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
if not batches or not slot_files:
    st.info(f"Put a message CSV in data/{queue}/ and a slots CSV in data/slots/.")
    st.stop()
batch = st.sidebar.selectbox("Message file", batches, format_func=lambda p: p.name)
slots_file = st.sidebar.selectbox("Slots file", slot_files, format_func=lambda p: p.name)
run = DATA / queue / "results" / batch.stem
has_key = bool(os.getenv("OPENROUTER_API_KEY"))
if not has_key:
    st.error("Add OPENROUTER_API_KEY to .env to classify and book.")

if st.button("Process queue", type="primary", disabled=not has_key):
    process(batch, queue, run, slots_file)

with st.form("paste", clear_on_submit=True):
    text = st.text_area("Paste a fault message")
    left, right = st.columns(2)
    code = left.selectbox("Alert code", ["Detect from text", "NONE", *SAFETY_CODES,
                                         "UI_a004", "CP_a004", "HVAC_w003", "WIP_w001"])
    center = right.selectbox("Service center", [f"{c} Service Center" for c in
                             ("Fremont", "San Jose", "Dublin", "Sacramento")])
    submitted = st.form_submit_button("Add to queue", disabled=not has_key)

if submitted and text.strip():
    if code == "Detect from text":
        found = re.findall(r"\b(ABS|BRK|ESP|EPAS|UI|CP|HVAC|WIP)_([aw]\d{3})\b", text, re.I)
        found = [f"{a.upper()}_{b.lower()}" for a, b in found]
        # If several codes are quoted, a safety code wins.
        code = next((c for c in found if c in SAFETY_CODES), found[0] if found else "NONE")
    now = datetime.now()
    new = {"message_id": f"PASTE-{now:%Y%m%d-%H%M%S-%f}",
           "received_at": now.isoformat(timespec="seconds"),
           "service_center": center, "vehicle_alert_code": code,
           "message_subject": text.strip().splitlines()[0][:80],
           "message_text": text.strip()}
    run.mkdir(parents=True, exist_ok=True)
    pasted = run / "pasted_messages.csv"
    pd.concat([read(pasted), pd.DataFrame([new])]).to_csv(pasted, index=False)
    process(batch, queue, run, slots_file)

if "error" in st.session_state:
    st.error("classify.py reported a problem:\n\n" + st.session_state.pop("error"))

messages = load_messages(batch, run)
classified = tags(messages, run)
booked = {r["message_id"]: r for r in read(run / "slot_results.csv").to_dict("records")
          if valid_booking(r)}

rows = []
for m in messages.to_dict("records"):
    mid = m["message_id"]
    urgency, fix, why = classified.get(mid, ("UNCLASSIFIED", "needs manual review", ""))
    code_hit = m["vehicle_alert_code"].strip()
    if code_hit in SAFETY_CODES and urgency != "UNCLASSIFIED":
        why = f"Safety code {code_hit}. {why}".strip()
    if urgency == "safety_urgent" and not why:
        why = "No reason saved"
    b = booked.get(mid)
    rows.append({
        "message_id": mid,
        "received_at": pd.to_datetime(m["received_at"]),
        "urgency": urgency,
        "reason": why,
        "fix path": fix,
        "booked slot": f"{b['slot_date']} {b['slot_start_time']}, {b['bay_id']} ({b['slot_id']})"
                       if b else "Not booked",
        "service center": m.get("service_center", ""),
    })
table = pd.DataFrame(rows)
table = table.sort_values(["urgency", "received_at"],
                          key=lambda c: c.map(RANK) if c.name == "urgency" else c)

total, urgent, slotted = st.columns(3)
total.metric("Total processed", len(classified))
urgent.metric("safety_urgent", int((table["urgency"] == "safety_urgent").sum()))
slotted.metric("Booked", len(booked))

waiting = len(table) - len(classified)
if waiting:
    st.warning(f"{waiting} message(s) are unclassified and listed first. "
               "Press Process queue, or review them by hand.")
held = table[(table["booked slot"] == "Not booked") & (table["urgency"] != "UNCLASSIFIED")]
if len(held):
    st.error(f"{len(held)} classified message(s) are not booked, including "
             f"{int((held['urgency'] == 'safety_urgent').sum())} safety_urgent. "
             "Contact safety_urgent customers now. If the slots file is out of date, "
             "add a current one to data/ and press Process queue.")

st.dataframe(table, hide_index=True, use_container_width=True)