"""Canonical JSON/CSV, verified hashes, strict decoding; no implicit repairs."""
from __future__ import annotations
import csv
from dataclasses import asdict, fields
from hashlib import sha256
import io
import json
from math import isfinite
from pathlib import Path
from typing import Any
from qosyu_research.models import (
    Depot, Request, Vehicle, Metadata, Instance, Route, RouteSchedule, Solution, Issue,
)
from qosyu_research.validation.schema import SchemaError, validate_instance, integer


def canonical_json(value: Any) -> bytes:
    return (json.dumps(value,sort_keys=True,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode("utf-8")


def matrix_bytes(matrix: tuple[tuple[int,...],...]) -> bytes:
    return ("".join(",".join(str(x) for x in row)+"\n" for row in matrix)).encode("ascii")


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def _error(code: str, message: str):
    raise SchemaError([Issue(code,message)])


def _record(cls, data: dict) -> dict:
    if not isinstance(data,dict):
        _error("JSON_TYPE",f"Expected object for {cls.__name__}")
    expected={f.name for f in fields(cls)}
    if set(data)!=expected:
        _error("JSON_FIELDS",f"{cls.__name__}: missing={expected-set(data)}, extra={set(data)-expected}")
    return dict(data)


def _derived(data: dict, field: str, authoritative: str, divisor: int) -> dict:
    if not isinstance(data,dict):
        _error("JSON_TYPE","Expected object")
    result=dict(data)
    if field not in result or authoritative not in result or not integer(result[authoritative]):
        _error("DERIVED_FIELD",f"Missing/integer authoritative field for {field}")
    value=result.pop(field)
    if type(value) not in (int,float) or not isfinite(value) or value != result[authoritative]/divisor:
        _error("DERIVED_FIELD",f"{field} contradicts {authoritative}")
    return result


def _request_dict(r: Request) -> dict:
    return {**asdict(r),"weight_kg":r.weight_kg,"service_time_min":r.service_time_min}


def _vehicle_dict(v: Vehicle) -> dict:
    return {**asdict(v),"capacity_kg":v.capacity_kg}


def _matrix_manifest(instance: Instance) -> dict:
    return {
        "row_order":list(instance.row_order),
        "distance":{"file":"distance_matrix.csv","units":"m","sha256":digest(matrix_bytes(instance.distance_matrix))},
        "time":{"file":"time_matrix.csv","units":"s","sha256":digest(matrix_bytes(instance.time_matrix))},
    }


def instance_payload(instance: Instance) -> dict:
    validate_instance(instance)
    matrices=_matrix_manifest(instance)
    metadata={**asdict(instance.metadata),"capacity_kg":instance.metadata.capacity_kg,
              "matrix_hashes":{name:matrices[name]["sha256"] for name in ("distance","time")}}
    return {"metadata":metadata, "depot":asdict(instance.depot),
            "requests":[_request_dict(r) for r in instance.requests],
            "vehicles":[_vehicle_dict(v) for v in instance.vehicles],
            "matrices":matrices}


def instance_digest(instance: Instance) -> str:
    return digest(canonical_json(instance_payload(instance)))


def write_new(path: Path, content: bytes) -> None:
    """Idempotent same bytes; refuse to overwrite different evidence."""
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        if path.read_bytes()!=content:
            raise FileExistsError(f"Refusing to overwrite different content: {path}")
        return
    with path.open("xb") as stream:
        stream.write(content)


def save_instance(instance: Instance, directory: str | Path) -> Path:
    payload=instance_payload(instance)
    directory=Path(directory)
    outputs={
        "distance_matrix.csv":matrix_bytes(instance.distance_matrix),
        "time_matrix.csv":matrix_bytes(instance.time_matrix),
        "matrix_metadata.json":canonical_json(payload["matrices"]),
        "instance.json":canonical_json(payload),
    }
    # Check all collisions first; manifest written last.
    for name,content in outputs.items():
        path=directory/name
        if path.exists() and path.read_bytes()!=content:
            raise FileExistsError(f"Refusing to overwrite different content: {path}")
    for name,content in outputs.items():
        write_new(directory/name,content)
    return directory/"instance.json"


def _read_json(path: Path):
    def unique_pairs(pairs):
        result={}
        for key,value in pairs:
            if key in result:
                _error("JSON_DUPLICATE_KEY",key)
            result[key]=value
        return result
    def reject_constant(value):
        _error("JSON_NUMBER",f"Nonfinite value {value}")
    try:
        return json.loads(path.read_text(encoding="utf-8"),
                          object_pairs_hook=unique_pairs,parse_constant=reject_constant)
    except (OSError,UnicodeError,json.JSONDecodeError) as error:
        _error("JSON_READ",str(error))


def _read_matrix(directory: Path, info: dict, expected_unit: str) -> tuple[tuple[int,...],...]:
    if not isinstance(info,dict) or set(info)!={"file","sha256","units"}:
        _error("MATRIX_METADATA","Wrong matrix descriptor")
    if info["units"]!=expected_unit:
        _error("MATRIX_UNITS",expected_unit)
    name=info["file"]
    if not isinstance(name,str) or Path(name).name!=name or "\\" in name or name in (".",".."):
        _error("MATRIX_PATH","Matrix must be a local bundle file")
    path=directory/name
    if path.is_symlink():
        _error("MATRIX_PATH","Matrix must not be a symlink")
    try:
        data=path.read_bytes()
    except OSError as error:
        _error("MATRIX_READ",str(error))
    if digest(data)!=info["sha256"]:
        _error("MATRIX_HASH",name)
    try:
        rows=list(csv.reader(io.StringIO(data.decode("ascii"))))
        if not rows or any(not row for row in rows):
            raise ValueError("Empty matrix or row")
        if any(not token.isascii() or not token.isdecimal() for row in rows for token in row):
            raise ValueError("Only unsigned integer CSV entries allowed")
        return tuple(tuple(int(token) for token in row) for row in rows)
    except (ValueError,UnicodeError,csv.Error) as error:
        _error("MATRIX_PARSE",str(error))


def load_instance(path: str | Path) -> Instance:
    path=Path(path)
    raw=_read_json(path)
    if not isinstance(raw,dict) or set(raw)!={"metadata","depot","requests","vehicles","matrices"}:
        _error("JSON_FIELDS","Wrong instance fields")
    if not isinstance(raw["requests"],list) or not isinstance(raw["vehicles"],list):
        _error("JSON_TYPE","Requests and vehicles must be arrays")
    matrix_info=raw["matrices"]
    if not isinstance(matrix_info,dict) or set(matrix_info)!={"row_order","distance","time"}:
        _error("MATRIX_METADATA","Wrong matrix manifest")
    if not isinstance(matrix_info["row_order"],list) or not all(type(x) is str for x in matrix_info["row_order"]):
        _error("ROW_ORDER","Expected string array")
    if _read_json(path.parent/"matrix_metadata.json")!=matrix_info:
        _error("MATRIX_METADATA","External and embedded matrix metadata differ")
    distance=_read_matrix(path.parent,matrix_info["distance"],"m")
    time=_read_matrix(path.parent,matrix_info["time"],"s")
    metadata=_derived(raw["metadata"],"capacity_kg","capacity_g",1000)
    hashes=metadata.pop("matrix_hashes",None)
    if hashes!={name:matrix_info[name]["sha256"] for name in ("distance","time")}:
        _error("MATRIX_HASH","metadata.matrix_hashes inconsistent")
    metadata=Metadata(**_record(Metadata,metadata))
    depot=Depot(**_record(Depot,raw["depot"]))
    requests=[]
    for r in raw["requests"]:
        data=_derived(_derived(r,"weight_kg","weight_g",1000),"service_time_min","service_time_s",60)
        requests.append(Request(**_record(Request,data)))
    vehicles=[]
    for v in raw["vehicles"]:
        data=_record(Vehicle,_derived(v,"capacity_kg","capacity_g",1000))
        if not isinstance(data["supported_materials"],list):
            _error("JSON_TYPE","supported_materials must be array")
        data["supported_materials"]=tuple(data["supported_materials"])
        vehicles.append(Vehicle(**data))
    instance=Instance(metadata,depot,tuple(requests),tuple(vehicles),
                      tuple(matrix_info["row_order"]),distance,time)
    validate_instance(instance)
    return instance


def save_solution(solution: Solution, path: str | Path) -> None:
    write_new(Path(path),canonical_json(asdict(solution)))


def load_solution(path: str | Path) -> Solution:
    raw=_record(Solution,_read_json(Path(path)))
    if not isinstance(raw["routes"],list) or not isinstance(raw["schedules"],list):
        _error("JSON_TYPE","routes/schedules must be arrays")
    routes=[]
    for item in raw["routes"]:
        r=_record(Route,item)
        if not isinstance(r["request_ids"],list) or not all(type(x) is str for x in r["request_ids"]):
            _error("JSON_TYPE","request_ids must be string array")
        r["request_ids"]=tuple(r["request_ids"])
        routes.append(Route(**r))
    schedules=[]
    for item in raw["schedules"]:
        s=_record(RouteSchedule,item)
        if not isinstance(s["service_starts_s"],list):
            _error("JSON_TYPE","service_starts_s must be array")
        s["service_starts_s"]=tuple(s["service_starts_s"])
        schedules.append(RouteSchedule(**s))
    return Solution(tuple(routes),tuple(schedules),raw["total_distance_m"],raw["total_load_g"])

