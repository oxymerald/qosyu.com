"""Exact integer rounding; no floating-point square-root boundary errors."""
from math import isqrt


def planar_matrices(points: tuple[tuple[int,int],...]):
    if not points or any(len(p)!=2 or any(type(x) is not int for x in p) for p in points):
        raise ValueError("Expected nonempty integer coordinates")
    rows=[]
    for x,y in points:
        row=[]
        for a,b in points:
            square=(x-a)**2+(y-b)**2
            floor=isqrt(square)
            row.append(floor+int(floor*floor!=square))
        rows.append(tuple(row))
    distance=tuple(rows)
    time=tuple(tuple((3*d+24)//25 for d in row) for row in distance)
    return distance,time

