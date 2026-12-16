"""Erlang C: the standard contact center formula that turns contact volume into agents needed.

traffic (Erlangs) A = contacts per interval x average handle time / interval length
erlang_c(N, A)     = chance a contact has to wait at all, with N agents
service_level      = share answered within T seconds = 1 - P(wait) x e^(-(N - A) x T / AHT)
"""
import math


def erlang_c(n, a):
    if n <= a:
        return 1.0
    # Erlang B by its stable recursion, then convert to C (avoids huge factorials)
    b = 1.0
    for k in range(1, n + 1):
        b = a * b / (k + a * b)
    return n * b / (n - a * (1 - b))


def service_level(n, a, aht, t):
    if n <= a:
        return 0.0
    return 1 - erlang_c(n, a) * math.exp(-(n - a) * t / aht)


def agents_needed(contacts, aht, interval_sec=1800, target=0.80, t=30):
    """Fewest agents on queue that hit the service level target (e.g. 80% answered in 30 s)."""
    a = contacts * aht / interval_sec
    n = max(1, math.floor(a) + 1)
    while service_level(n, a, aht, t) < target:
        n += 1
    return n


if __name__ == "__main__":
    # Check the fast recursion against the textbook factorial formula.
    # 100 calls per 30 min at 180 s AHT = 10 Erlangs: 13 agents answer 79.6% in 20 s, 14 agents 88.8%.
    a = 100 * 180 / 1800
    for n in (11, 13, 20):
        top = a ** n / math.factorial(n) * n / (n - a)
        assert abs(erlang_c(n, a) - top / (sum(a ** k / math.factorial(k) for k in range(n)) + top)) < 1e-12
    assert abs(service_level(13, a, 180, 20) - 0.7956) < 0.001
    assert agents_needed(100, 180, 1800, 0.80, 20) == 14
    assert erlang_c(5, 6) == 1.0 and service_level(5, 6, 180, 20) == 0
    print("erlang ok", round(service_level(13, a, 180, 20), 3))
