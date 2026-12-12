"""
Where to fuel up, and how much, along a fixed route. The truck starts with a full tank.

Fuel is counted in miles of range: the tank holds `range_miles`, and m miles of range
cost (m / mpg) * price.

1. Choose the stations (only when stop_cost > 0). The purely cheapest plan can be silly:
   15 stops from New York to Los Angeles, some buying a gallon to save a fraction of a
   cent. A dynamic program over (station, whole miles of fuel) picks the stations that
   minimize fuel cost + stop_cost per stop.
2. Buy the cheapest fuel at those stations (`cheapest_fill`, the classic greedy, optimal
   for a fixed set of stations): if a cheaper station is within reach, buy just enough to
   get to the first one; otherwise fill up and go to the cheapest station in reach.

The unit tests check both against a brute-force search on random routes.
"""

import math

import numpy as np

from . import TripError

EPSILON = 1e-9


def plan_fuel_stops(stations: list[dict], total_miles: float, range_miles: float, mpg: float,
                    stop_cost: float = 0.0) -> list[dict]:
    """
    stations: dicts with 'mile' (along the route) and 'price' ($/gal).
    Returns the stops in order: {station, gallons, cost, fuel_on_arrival_gallons}.
    Raises TripError (422) if some stretch is longer than the range with no station.
    """
    stations = sorted((s for s in stations if 0 <= s['mile'] <= total_miles), key=lambda s: s['mile'])
    if stop_cost <= 0:
        return cheapest_fill(stations, total_miles, range_miles, mpg)

    # 1. Dynamic program. cost[f] = cheapest way to be at the current point with f miles of fuel.
    capacity = int(range_miles)
    positions = [0] + [round(s['mile']) for s in stations] + [round(total_miles)]
    levels = np.arange(capacity + 1)
    cost = np.full(capacity + 1, np.inf)
    cost[capacity] = 0.0                     # full tank at the start
    decisions = []                           # per station: (stopped here?, fuel on arrival) for each fuel level
    for k in range(len(positions) - 1):
        if k > 0:                            # station k-1: optionally stop and fill from level a up to f
            per_mile = stations[k - 1]['price'] / mpg
            shifted = cost - levels * per_mile
            best_before = np.minimum.accumulate(shifted)
            arrival = np.maximum.accumulate(np.where(shifted <= best_before, levels, 0))
            with_stop = best_before + levels * per_mile + stop_cost
            stopped = with_stop < cost
            decisions.append((stopped, arrival))
            cost = np.where(stopped, with_stop, cost)
        leg = positions[k + 1] - positions[k]
        if leg > capacity:
            return cheapest_fill(stations, total_miles, range_miles, mpg)   # raises the right error
        cost = np.concatenate((cost[leg:], np.full(leg, np.inf)))           # drive the leg
        if not np.isfinite(cost).any():
            return cheapest_fill(stations, total_miles, range_miles, mpg)

    level, chosen = int(np.argmin(cost)), []
    for k in range(len(positions) - 2, -1, -1):  # walk back from the finish
        level += positions[k + 1] - positions[k]
        if k > 0 and decisions[k - 1][0][level]:
            chosen.append(stations[k - 1])
            level = int(decisions[k - 1][1][level])

    # 2. Exact amounts at the chosen stations. Positions were rounded to whole miles above, so if
    # that made a leg look shorter than it is, plan with every station instead.
    try:
        return cheapest_fill(chosen[::-1], total_miles, range_miles, mpg)
    except TripError:
        return cheapest_fill(stations, total_miles, range_miles, mpg)


def cheapest_fill(stations: list[dict], total_miles: float, range_miles: float, mpg: float) -> list[dict]:
    """Cheapest fuel purchases using only `stations` (sorted by mile). Nodes: start, stations, finish."""
    positions = [0.0] + [s['mile'] for s in stations] + [total_miles]
    prices = [math.inf] + [s['price'] for s in stations] + [0.0]   # nothing to buy at the start; finish counts as free
    last = len(positions) - 1

    next_cheaper = [last] * len(positions)   # first strictly cheaper node after each node
    pending = []
    for k, price in enumerate(prices):
        while pending and price < prices[pending[-1]]:
            next_cheaper[pending.pop()] = k
        pending.append(k)

    stops, i, fuel = [], 0, range_miles
    while i < last:
        reach = positions[i] + range_miles
        target = next_cheaper[i]
        if positions[target] <= reach + EPSILON:
            buy = positions[target] - positions[i] - fuel                # just enough to get there
        else:
            in_reach = [k for k in range(i + 1, last + 1) if positions[k] <= reach + EPSILON]
            if not in_reach:
                raise TripError(422, 'no_fuel_in_range',
                                f'No fuel station within the {range_miles:.0f}-mile range between mile '
                                f'{positions[i]:.0f} and mile {positions[i + 1]:.0f} of the route.')
            target = min(in_reach, key=lambda k: (prices[k], -k))        # cheapest; furthest on a tie
            buy = range_miles - fuel                                     # fill up
        if i > 0 and buy > EPSILON:
            stops.append({'station': stations[i - 1], 'gallons': buy / mpg, 'cost': buy / mpg * prices[i],
                          'fuel_on_arrival_gallons': fuel / mpg})
            fuel += buy
        fuel = max(fuel - (positions[target] - positions[i]), 0.0)
        i = target
    return stops
