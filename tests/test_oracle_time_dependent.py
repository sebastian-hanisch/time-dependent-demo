"""Unabhängiges Orakel für das zeitabhängige Routing: eigene Fahrzeitauswertung mit np.interp, Bellman-Ford-artige Relaxation der Ankunftszeiten (gilt bei FIFO und mit Warten) statt Dijkstra, und Brute-Force über alle
einfachen Routen. Geprüft werden Fahrzeit, Warten (Minimum über alle späteren Abfahrten), FIFO-Erkennung, zeitabhängiges Dijkstra mit und ohne Warten, die Profilsuche (mit und ohne Schranke) und die Routenauswertung
auf Zufallsgraphen mit und ohne Überholen, unerreichbaren Zielen und Abfahrten nach Mitternacht."""

import numpy as np
import pytest

import td_algorithm as alg
import td_graph as TG
from td_graph import DAY, K, STEP, from_arcs

INF = float("inf")
GRID = np.arange(K) * STEP
DEPARTS = (0.0, 100.0, 377.5, 431.0, 480.0, 700.0, 1015.0, 1439.0, 1440.0, 1500.0, 2000.0)


def o_arr(g, k, t):
    return t + float(np.interp(t, GRID, g.tab[k]))


def o_arr_wait(g, k, t):
    return min(o_arr(g, k, x) for x in [t] + [x for x in GRID if x >= t])


def sources(g):
    return np.repeat(np.arange(g.n), np.diff(g.indptr))


def relax_oracle(g, s, depart, wait):
    arr, src = [INF] * g.n, sources(g)
    arr[s] = float(depart)
    for _ in range(g.n + 1):
        changed = False
        for k in range(g.m):
            u, v = int(src[k]), int(g.indices[k])
            if arr[u] < INF:
                a = o_arr_wait(g, k, arr[u]) if wait else o_arr(g, k, arr[u])
                if a < arr[v] - 1e-12:
                    arr[v], changed = a, True
        if not changed:
            break
    return arr


def dfs_oracle(g, s, t, depart, wait):
    best, seen = [INF], {s}

    def rec(v, a):
        if v == t:
            best[0] = min(best[0], a)
            return
        for k in range(g.indptr[v], g.indptr[v + 1]):
            w = int(g.indices[k])
            if w not in seen:
                seen.add(w)
                rec(w, o_arr_wait(g, k, a) if wait else o_arr(g, k, a))
                seen.discard(w)
    rec(s, float(depart))
    return best[0]


def random_graph(rng, fifo):
    n, profiles = int(rng.integers(2, 8)), []
    for _ in range(int(rng.integers(1, 4))):
        steps = rng.uniform(-0.4, 0.4, K - 1) if fifo else rng.uniform(-5, 5, K - 1)
        profiles.append(np.clip(2.0 + np.cumsum(np.concatenate([[0.0], steps])), 0.3, 6.0 if fifo else 20.0))
    arcs = [(int(u), int(v), float(rng.integers(1, 12)), int(rng.integers(0, len(profiles)))) for u, v in rng.integers(0, n, (int(rng.integers(0, 3 * n)), 2))]
    return from_arcs(n, arcs, profiles, rng.random((n, 2)), directed=bool(rng.integers(0, 2)))


def same(a, b):
    return all(x == y or abs(x - y) < 1e-7 for x, y in zip(a, b))


def test_travel_time_waiting_and_fifo_detection_equal_the_oracle():
    rng = np.random.default_rng(21)
    for it in range(120):
        g = random_graph(rng, it % 2 == 0)
        for k in range(min(g.m, 3)):
            for t in list(rng.uniform(-10, 1500, 10)) + [0.0, 30.0, 1440.0]:
                assert TG.tau(g.tab_l[k], t) == pytest.approx(float(np.interp(t, GRID, g.tab[k])))
                assert TG.arrival_waiting(g.tab_l[k], g.wait_l[k], t) == pytest.approx(o_arr_wait(g, k, t))
        dense = np.linspace(0, DAY, 2881)
        fifo = all(np.all(np.diff([o_arr(g, k, t) for t in dense]) >= -1e-9) for k in range(g.m))
        assert g.is_fifo() == fifo


def test_td_dijkstra_equals_the_relaxation_oracle_with_and_without_waiting_and_never_beats_brute_force():
    rng = np.random.default_rng(22)
    for it in range(120):
        fifo = it % 2 == 0
        g = random_graph(rng, fifo)
        s, t = int(rng.integers(0, g.n)), int(rng.integers(0, g.n))
        for d in DEPARTS:
            res, resw = alg.td_dijkstra(g, s, d), alg.td_dijkstra(g, s, d, None, wait=True)
            assert same(resw.arrival, relax_oracle(g, s, d, True))                                          # mit Warten stimmt es auch ohne FIFO
            if g.is_fifo():
                assert same(res.arrival, relax_oracle(g, s, d, False)) and same(res.arrival, resw.arrival)
            elif g.n <= 6:
                bf = dfs_oracle(g, s, t, d, False)
                assert res.arrival[t] >= bf - 1e-7 or bf == INF
            if g.n <= 6:
                assert resw.arrival[t] == pytest.approx(dfs_oracle(g, s, t, d, True))
            for v in range(g.n):
                if v != s and np.isfinite(res.arrival[v]):
                    assert TG.route_arrival(g, res.route(g, v), d) == pytest.approx(res.arrival[v])


def test_profile_search_equals_the_oracle_at_every_departure_with_and_without_the_bound():
    rng = np.random.default_rng(23)
    checked = 0
    for it in range(80):
        g = random_graph(rng, True)
        s, t = int(rng.integers(0, g.n)), int(rng.integers(0, g.n))
        for prune in (True, False):
            F, _ = alg.profile_search(g, s, t, prune=prune)
            if F is None:
                assert not np.isfinite(relax_oracle(g, s, 0.0, False)[t])
                continue
            for x in list(np.linspace(0, DAY, 49)) + list(rng.uniform(0, DAY, 15)):
                assert alg._ev(F, x) == pytest.approx(relax_oracle(g, s, x, False)[t], abs=1e-6)
                checked += 1
    assert checked > 500
