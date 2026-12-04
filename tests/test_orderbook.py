import numpy as np
import pytest

from market_arena.orderbook import OrderBook


def test_resting_order_sets_the_trade_price():
    book = OrderBook()
    book.submit(owner=0, side="sell", price=100, qty=1)
    _, trades = book.submit(owner=1, side="buy", price=105, qty=1)
    assert [(t.price, t.buyer, t.seller) for t in trades] == [(100, 1, 0)]
    assert book.best_ask() is None and book.best_bid() is None


def test_price_priority_then_time_priority():
    book = OrderBook()
    book.submit(0, "sell", 101, 1)
    first, _ = book.submit(1, "sell", 100, 1)
    second, _ = book.submit(2, "sell", 100, 1)
    _, trades = book.submit(3, "buy", 101, 3)
    assert [t.resting_order_id for t in trades[:2]] == [first, second]
    assert [t.price for t in trades] == [100, 100, 101]


def test_partial_fill_rests_the_remainder():
    book = OrderBook()
    book.submit(0, "sell", 100, 2)
    order_id, trades = book.submit(1, "buy", 100, 5)
    assert sum(t.qty for t in trades) == 2
    assert book.depth("buy") == [(100, 3)]
    assert book.get(order_id).qty == 3


def test_cancel_removes_the_order_once():
    book = OrderBook()
    order_id, _ = book.submit(0, "buy", 99, 4)
    assert book.cancel(order_id) is True
    assert book.cancel(order_id) is False
    assert book.best_bid() is None


def test_no_trade_when_prices_do_not_cross():
    book = OrderBook()
    book.submit(0, "sell", 101, 1)
    _, trades = book.submit(1, "buy", 100, 1)
    assert trades == []
    assert (book.best_bid(), book.best_ask()) == (100, 101)


def test_rejects_non_positive_inputs():
    book = OrderBook()
    with pytest.raises(ValueError):
        book.submit(0, "buy", 0, 1)
    with pytest.raises(ValueError):
        book.submit(0, "buy", 10, 0)


def test_book_never_crosses_under_random_flow():
    rng = np.random.default_rng(0)
    book = OrderBook()
    live: list[int] = []
    for _ in range(5000):
        if live and rng.random() < 0.3:
            book.cancel(live.pop(int(rng.integers(len(live)))))
        else:
            side = "buy" if rng.random() < 0.5 else "sell"
            order_id, _ = book.submit(
                int(rng.integers(8)), side, int(rng.integers(90, 111)), int(rng.integers(1, 6))
            )
            live.append(order_id)
        bid, ask = book.best_bid(), book.best_ask()
        assert bid is None or ask is None or bid < ask
