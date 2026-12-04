from math import ceil, floor, sqrt
import numpy as np
from .config import CONFIG


class CoordinateGenerationError(RuntimeError):
    pass


def generate_coordinates(N: int,pattern: str,geometry,cluster_assignment) -> tuple[tuple[int,int],...]:
    bound=CONFIG["coordinate_max_m"]
    center=None
    labels=None
    cells=None
    if pattern=="CLUSTERED":
        center=geometry.uniform(CONFIG["cluster_center_min_m"],CONFIG["cluster_center_max_m"],size=2)
    elif pattern=="MULTI_CLUSTER":
        labels=np.repeat(np.arange(4),[N//4+(i<N%4) for i in range(4)])
        labels=cluster_assignment.permutation(labels)
    elif pattern=="SPARSE":
        k=ceil(sqrt(N))
        cells=geometry.permutation(k*k)[:N]
    elif pattern!="UNIFORM":
        raise ValueError("Unknown spatial pattern")
    points=[]
    occupied={tuple(CONFIG["depot_xy_m"])}
    for i in range(N):
        for _ in range(CONFIG["coordinate_attempt_limit"]):
            if pattern=="UNIFORM":
                raw=geometry.uniform(0,bound,size=2)
            elif pattern=="CLUSTERED":
                raw=center+geometry.normal(0,CONFIG["cluster_sigma_m"],size=2)
            elif pattern=="MULTI_CLUSTER":
                c=CONFIG["multi_cluster_centers_m"][int(labels[i])]
                raw=np.asarray(c)+geometry.normal(0,CONFIG["multi_cluster_sigma_m"],size=2)
            else:
                row,col=divmod(int(cells[i]),k)
                jitter=geometry.uniform(*CONFIG["sparse_jitter_fraction"],size=2)
                raw=np.array([(col+jitter[0])*bound/k,(row+jitter[1])*bound/k])
            if not all(0<=float(x)<=bound for x in raw):
                continue
            xy=tuple(floor(float(x)+0.5) for x in raw)
            if xy in occupied:
                continue
            points.append(xy)
            occupied.add(xy)
            break
        else:
            raise CoordinateGenerationError(f"Request {i+1}: 10000 coordinate attempts exhausted")
    return tuple(points)

