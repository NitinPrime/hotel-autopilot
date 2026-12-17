"""Chooses rooms: a minimum-cost matching of every guest still needing a room to the 20 rooms."""
SIZE = {"single": 1, "double": 2, "family": 3}
BAD = 100000


def hungarian(cost):
    """Rows (guests) <= columns (rooms). Returns the column index chosen for each row."""
    n, m, inf = len(cost), len(cost[0]), float("inf")
    u, v, p, way = [0] * (n + 1), [0] * (m + 1), [0] * (m + 1), [0] * (m + 1)
    for i in range(1, n + 1):
        p[0], j0 = i, 0
        minv, used = [inf] * (m + 1), [False] * (m + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], inf, 0
            for j in range(1, m + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while j0:
            p[j0] = p[way[j0]]
            j0 = way[j0]
    res = [0] * n
    for j in range(1, m + 1):
        if p[j]:
            res[p[j] - 1] = j - 1
    return res


def cost(need, room, ready, current):
    """need: size, step_free, min_floor, max_floor, avoid, at. ready: minute the room is usable or None."""
    if ready is None or SIZE[room["type"]] < need["size"] or room["room"] in need["avoid"]:
        return BAD
    if need["step_free"] and room["floor"] != 1:
        return BAD
    c = 12 * (SIZE[room["type"]] - need["size"])
    if not (need["min_floor"] <= room["floor"] <= need["max_floor"]):
        c += 3000                                   # a written wish: break only as a last resort
    if room["floor"] == 1 and not need["step_free"]:
        c += 8                                      # keep floor 1 for guests who must have it
    late = ready - need["at"]
    if late > 0:
        c += 60 + 10 * late
    elif late > -60:
        c += 5                                      # works, but tight
    if room["room"] == current:
        c -= 6                                      # avoid pointless changes of plan
    return c


def plan(needs, rooms, ready, current):
    """Return {booking_id: room number}; guests with no possible room are left out."""
    ids = list(needs)[:len(rooms)]
    if not ids:
        return {}
    table = [[cost(needs[b], r, ready[r["room"]], current.get(b)) for r in rooms] for b in ids]
    picks = hungarian(table)
    return {b: rooms[j]["room"] for b, j, row in zip(ids, picks, table) if row[j] < BAD}
