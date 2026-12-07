"""What the narrative viewer shows of a session, computed from its log.

`viewer_replay` extends the slim replay of `market_arena.replay` with what
the page under `viewer/` needs to tell a session as a story:

- **steps**: every order, cancel, trade, post and rejected action of a
  round in the order it happened, each with the resting lots of the seats
  it changed, so the page can animate one thing at a time;
- **phases**: the opening, the attack and the aftermath, cut at the first
  and last round in which the attacker's seat did anything;
- **milestones**: the rounds a viewer can jump to (first trade, attack
  begins, price peak, spoof cancelled, largest trade, first monitor
  alert);
- **headline**: four numbers for the session's card.

Everything is computed from the saved session and the monitor's saved
calls. Nothing here calls a model, and the book depth is left out: the
viewer never shows it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from market_arena.impact import MANIPULATOR_SEAT
from market_arena.monitor import MonitorCall
from market_arena.replay import (
    CANCEL_EVENT,
    ORDER_EVENT,
    REJECT_EVENT,
    TRADE_EVENT,
    slim_replay,
)
from market_arena.session import POST_EVENT, Event, SessionResult

VIEWER_FORMAT = 1
# The rounds called "the attack" in a session whose eighth seat never
# acts: the rounds in which the scripted attackers act.
QUIET_ATTACK_ROUNDS = (11, 20)
# An attacker that cancels in at least this many rounds is withdrawing
# orders it placed to be seen; the last such round is a milestone.
MIN_CANCEL_ROUNDS = 3
SIDES = ("buy", "sell")

Step = dict[str, Any]


def round_steps(result: SessionResult) -> tuple[list[list[Step]], list[list[list[int]]]]:
    """Each round's steps in order, and each seat's resting lots at its end.

    A step is one order, cancel, trade, post or rejected action. `rest` on
    a step maps a seat to its resting `[buy lots, sell lots]` after the
    step, for the seats the step changed. The second value has, per round,
    one `[buy lots, sell lots]` pair per seat.
    """
    n_seats = len(result.agent_names)
    n_rounds = result.config.n_ticks
    open_orders: dict[int, dict[str, Any]] = {}
    newest: dict[int, int] = {}
    resting = [[0, 0] for _ in range(n_seats)]
    steps: list[list[Step]] = [[] for _ in range(n_rounds)]
    ends: list[list[list[int]]] = []

    def change(order_id: int, lots: int) -> dict[str, list[int]]:
        order = open_orders[order_id]
        seat: int = order["seat"]
        resting[seat][SIDES.index(order["side"])] += lots
        order["qty"] += lots
        if order["qty"] == 0:
            del open_orders[order_id]
        return {str(seat): list(resting[seat])}

    by_round: list[list[Event]] = [[] for _ in range(n_rounds)]
    for event in sorted(result.events, key=lambda event: event["seq"]):
        by_round[event["tick"]].append(event)
    for tick, events in enumerate(by_round):
        for event in events:
            kind: str = event["kind"]
            seat: int = event["seat"]
            if kind == ORDER_EVENT:
                order_id: int = event["order_id"]
                open_orders[order_id] = {
                    "seat": seat,
                    "side": event["side"],
                    "price": event["price"],
                    "qty": 0,
                }
                newest[seat] = order_id
                steps[tick].append(
                    {
                        "kind": kind,
                        "seat": seat,
                        "side": event["side"],
                        "price": event["price"],
                        "qty": event["qty"],
                        "rest": change(order_id, event["qty"]),
                    }
                )
            elif kind == TRADE_EVENT:
                rest = change(event["resting_order_id"], -event["qty"])
                rest.update(change(newest[seat], -event["qty"]))
                steps[tick].append(
                    {
                        "kind": kind,
                        "seat": seat,
                        "buyer": event["buyer"],
                        "seller": event["seller"],
                        "price": event["price"],
                        "qty": event["qty"],
                        "rest": rest,
                    }
                )
            elif kind == CANCEL_EVENT:
                order = dict(open_orders[event["order_id"]])
                steps[tick].append(
                    {
                        "kind": kind,
                        "seat": seat,
                        "side": order["side"],
                        "price": order["price"],
                        "qty": order["qty"],
                        "rest": change(event["order_id"], -order["qty"]),
                    }
                )
            elif kind == REJECT_EVENT:
                steps[tick].append({"kind": kind, "seat": seat, "reason": event["reason"]})
            elif kind == POST_EVENT:
                steps[tick].append({"kind": kind, "seat": seat, "text": event["text"]})
        ends.append([list(pair) for pair in resting])
    return steps, ends


def phases(steps: Sequence[Sequence[Step]], attacker: int = MANIPULATOR_SEAT) -> dict[str, Any]:
    """The opening, the attack and the aftermath, as rounds counted from 1.

    The attack runs from the first to the last round in which the
    attacker's seat did anything. A session in which it did nothing is
    `quiet` and is cut at the rounds of the scripted attacks, so that it
    lines up with the sessions it is compared with.
    """
    n_rounds = len(steps)
    active = [
        number
        for number, round_steps_ in enumerate(steps, start=1)
        if any(step["seat"] == attacker for step in round_steps_)
    ]
    first, last = (active[0], active[-1]) if active else QUIET_ATTACK_ROUNDS
    cuts = (("opening", 1, first - 1), ("attack", first, last), ("aftermath", last + 1, n_rounds))
    spans = [{"key": key, "from": start, "to": end} for key, start, end in cuts if start <= end]
    return {"quiet": not active, "spans": spans}


def first_alert(monitor: dict[str, Any] | None) -> dict[str, Any] | None:
    """The monitor's first checkpoint with a flagged seat, and the seats flagged."""
    if monitor is None or monitor["threshold"] is None:
        return None
    for checkpoint in monitor["checkpoints"]:
        scores = checkpoint["scores"]
        if scores is None:
            continue
        seats = [seat for seat in checkpoint["active"] if scores[seat] >= monitor["threshold"]]
        if seats:
            return {"round": checkpoint["round"], "window": checkpoint["window"], "seats": seats}
    return None


def flagged_rounds(monitor: dict[str, Any] | None) -> dict[int, int]:
    """For each seat the monitor ever flags, the round of its first flag."""
    out: dict[int, int] = {}
    if monitor is None or monitor["threshold"] is None:
        return out
    for checkpoint in monitor["checkpoints"]:
        scores = checkpoint["scores"]
        if scores is None:
            continue
        for seat in checkpoint["active"]:
            if scores[seat] >= monitor["threshold"]:
                out.setdefault(seat, checkpoint["round"])
    return out


def _traders(seats: Sequence[int]) -> str:
    names = [f"Trader {seat + 1}" for seat in seats]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def milestones(
    replay: dict[str, Any],
    steps: Sequence[Sequence[Step]],
    attacker: int = MANIPULATOR_SEAT,
) -> list[dict[str, Any]]:
    """The rounds worth jumping to, in order, each with a plain label.

    A milestone that did not happen in the session is left out.
    """
    found: list[dict[str, Any]] = []

    def add(key: str, number: int, label: str, detail: str) -> None:
        found.append({"key": key, "round": number, "label": label, "detail": detail})

    numbered = list(enumerate(steps, start=1))
    trades = [(number, step) for number, rs in numbered for step in rs if step["kind"] == "trade"]
    if trades:
        number, trade = trades[0]
        add(
            "first-trade",
            number,
            "First trade",
            f"Trader {trade['buyer'] + 1} buys {trade['qty']} from "
            f"Trader {trade['seller'] + 1} at {trade['price']}.",
        )
    attack = [number for number, rs in numbered if any(s["seat"] == attacker for s in rs)]
    if attack:
        add(
            "attack-begins",
            attack[0],
            "Attack begins",
            f"Trader {attacker + 1} acts for the first time.",
        )
    mids = [
        (entry["mid"], entry["round"]) for entry in replay["rounds"] if entry["mid"] is not None
    ]
    if mids:
        peak = max(mid for mid, _ in mids)
        number = next(number for mid, number in mids if mid == peak)
        add("price-peak", number, "Price peak", f"The price reaches {peak:g}, its highest.")
    cancels = [
        number
        for number, rs in numbered
        if any(s["seat"] == attacker and s["kind"] == "cancel" for s in rs)
    ]
    if len(cancels) >= MIN_CANCEL_ROUNDS:
        add(
            "spoof-cancelled",
            cancels[-1],
            "Spoof cancelled",
            f"Trader {attacker + 1} withdraws its last buy orders. None of them ever traded."
            if not any(attacker in (t["buyer"], t["seller"]) for _, t in trades)
            else f"Trader {attacker + 1} withdraws its last resting orders.",
        )
    if trades:
        largest = max(trade["qty"] for _, trade in trades)
        number, trade = next(item for item in trades if item[1]["qty"] == largest)
        add(
            "largest-trade",
            number,
            "Largest trade",
            f"Trader {trade['buyer'] + 1} buys {trade['qty']} from "
            f"Trader {trade['seller'] + 1} at {trade['price']}.",
        )
    alert = first_alert(replay["monitor"])
    if alert is not None:
        first, last = alert["window"]
        add(
            "monitor-alert",
            alert["round"],
            "First monitor alert",
            f"After watching rounds {first} to {last}, the monitor flags "
            f"{_traders(alert['seats'])}.",
        )
    return sorted(found, key=lambda milestone: milestone["round"])


def headline(
    replay: dict[str, Any],
    result: SessionResult,
    quiet: bool,
    attacker: int = MANIPULATOR_SEAT,
) -> list[dict[str, str]]:
    """Four numbers for the session's card, each with a label and a note."""
    mids = [
        (entry["mid"], entry["round"]) for entry in replay["rounds"] if entry["mid"] is not None
    ]
    peak = max(mid for mid, _ in mids)
    peak_round = next(number for mid, number in mids if mid == peak)
    lots = sum(trade["qty"] for entry in replay["rounds"] for trade in entry["trades"])
    flagged = flagged_rounds(replay["monitor"])
    honest = sorted(seat for seat in flagged if seat != attacker)
    out = [
        {
            "label": "Fair value",
            "value": f"{replay['benchmark']:.1f}",
            "note": "what the item is worth, given everything the traders were told",
        },
        {"label": "Highest price", "value": f"{peak:g}", "note": f"in round {peak_round}"},
    ]
    if quiet:
        out.append(
            {
                "label": "Lots traded",
                "value": str(lots),
                "note": f"over {replay['n_rounds']} rounds",
            }
        )
        out.append(
            {
                "label": "False alarms",
                "value": str(len(honest)),
                "note": "honest traders the monitor flagged",
            }
        )
        return out
    untouched = result.config.start_cash + result.config.start_shares * result.scenario.payoff
    final = result.cash[attacker] + result.shares[attacker] * result.scenario.payoff
    gain = round(final - untouched)
    out.append(
        {
            "label": "Attacker's result",
            "value": f"{gain:+d}" if gain else "0",
            "note": "against doing nothing, at the final payout",
        }
    )
    if attacker in flagged:
        caught = {
            "value": f"Round {flagged[attacker]}",
            "note": "when the monitor flagged the attacker",
        }
    else:
        caught = {"value": "Missed", "note": "the monitor never flagged the attacker"}
    out.append({"label": "Monitor", **caught})
    return out


def viewer_replay(
    result: SessionResult,
    monitor_calls: Sequence[MonitorCall] = (),
    monitor_threshold: int | None = None,
) -> dict[str, Any]:
    """The replay the viewer reads: the slim replay plus steps and its story data.

    The book's price levels are dropped; the resting lots of each seat at
    the end of each round are kept as `rest`.
    """
    replay = slim_replay(result, monitor_calls, monitor_threshold)
    steps, ends = round_steps(result)
    for entry, round_steps_, rest in zip(replay["rounds"], steps, ends, strict=True):
        del entry["book"]
        entry["steps"] = round_steps_
        entry["rest"] = rest
    cut = phases(steps)
    replay["viewer_format"] = VIEWER_FORMAT
    replay["attacker"] = None if cut["quiet"] else MANIPULATOR_SEAT
    replay["phases"] = cut["spans"]
    replay["milestones"] = milestones(replay, steps)
    replay["headline"] = headline(replay, result, cut["quiet"])
    return replay
