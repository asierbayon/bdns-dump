#!/usr/bin/env python3
"""Descarga la BDNS (SNPSAP) de forma educada y reanudable, solo personas jurídicas.

Fuente: API pública del SNPSAP (IGAE), sin clave:
  https://www.infosubvenciones.es/bdnstrans/api/  (Swagger: /bdnstrans/doc/swagger)

Reglas de cortesía (Buenas prácticas API SNPSAP): un solo hilo, pausa entre
peticiones, páginas de 10.000, User-Agent identificable, reintentos con espera
exponencial. La API solo sirve concesiones desde el 1 de enero de hace 4 años.

Uso:
  python3 scripts/fetch_bdns.py convocatorias
  python3 scripts/fetch_bdns.py concesiones --from 2022-01-01 --to 2026-12-02
  python3 scripts/fetch_bdns.py incremental --from 2026-11-25 [--to 2026-12-02]
  python3 scripts/fetch_bdns.py --self-test        # prueba del filtro de personas físicas

Solo biblioteca estándar. Python 3.9+.

Privacidad: a partir de 2025 la API publica concesiones a personas físicas con el
NIF enmascarado («***1234** NOMBRE APELLIDOS»). Este volcado NO las guarda: solo
se conservan filas cuyo identificador es un CIF/NIF de persona jurídica
(letras A-J, N, P-S, U-W, I + 7 dígitos + control). Se descartan, y solo se
cuentan en el manifiesto, los NIF enmascarados, DNI, NIE (X/Y/Z), NIF K/L/M y
cualquier beneficiario sin identificador reconocible.
"""
from __future__ import annotations

import argparse
import calendar
import csv
import gzip
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
WORK = DATA / ".work"
API = "https://www.infosubvenciones.es/bdnstrans/api/"
UA = "bdns-dump/1.0 (+https://github.com/asierbayon/bdns-dump; un solo hilo)"
PAGE_SIZES = (10000, 5000, 2500, 500)  # cada uno es múltiplo del siguiente
DELAY = float(os.environ.get("BDNS_DELAY", "1.0"))
MAX_TRIES = 8
FIRST_DATE = date(2022, 1, 1)  # la API no sirve nada anterior
MAX_FILE_BYTES = 80 * 1024 * 1024

CONC_COLUMNS = [
    "id", "codConcesion", "idConvocatoria", "numeroConvocatoria", "fechaConcesion",
    "fechaAlta", "beneficiario", "nif", "nombre", "instrumento", "importe",
    "ayudaEquivalente", "nivel1", "nivel2", "nivel3", "codigoInvente", "idPersona",
    "tieneProyecto", "convocatoria", "descripcionCooficial", "urlBR",
]
CONV_COLUMNS = [
    "id", "numeroConvocatoria", "descripcion", "descripcionLeng", "fechaRecepcion",
    "mrr", "nivel1", "nivel2", "nivel3", "codigoInvente",
]

# CIF/NIF de persona jurídica: letra de entidad + 7 dígitos + control (dígito o A-J).
# I: entidades de la emigración registradas en el exterior (p. ej. I20001818).
LEGAL_RE = re.compile(r"^[ABCDEFGHIJNPQRSUVW]\d{7}[0-9A-Z]$")


def log(msg: str) -> None:
    print(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}", flush=True)


def classify(beneficiario: str) -> tuple[str, str, str]:
    """Devuelve (categoria, nif, nombre). categoria='legal' solo para personas jurídicas."""
    text = (beneficiario or "").strip()
    if not text:
        return "other", "", ""
    token, _, rest = text.partition(" ")
    if token.startswith("*"):
        return "masked", "", ""
    compact = token.replace("-", "").upper()
    if LEGAL_RE.match(compact) and compact[0] not in "XYZKLM":
        return "legal", compact, rest.strip()
    if re.fullmatch(r"\d{8}[A-Z]", compact):
        return "dni", "", ""
    if re.fullmatch(r"[XYZ]\d{7}[A-Z]", compact):
        return "nie", "", ""
    return "other", "", ""


# ---------------------------------------------------------------- HTTP

class ApiError(Exception):
    pass


def decode_body(raw: bytes) -> str:
    """Decodifica el cuerpo de la API: UTF-8, y si falla cp1252 o latin-1."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return raw.decode("cp1252")
        except UnicodeDecodeError:
            return raw.decode("latin-1")


def get_json(path: str, params: dict) -> dict:
    url = API + path + "?" + urllib.parse.urlencode(params, safe="/")
    wait = 15.0
    last = ""
    for attempt in range(1, MAX_TRIES + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=180) as resp:
                raw = resp.read()
            text = decode_body(raw)
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                snippet = " ".join(text.strip().split())[:180]
                last = f"respuesta no JSON ({exc.msg}; {snippet!r})"
                raise ApiError(last)
            if isinstance(data, dict) and str(data.get("codigo") or "").startswith("ERR_"):
                last = f"{data.get('codigo')}: {data.get('error')}"
                raise ApiError(last)
            return data
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
            if exc.code == 400:  # error de validación: reintentar no sirve
                raise ApiError(f"{last} {exc.read()[:200]!r}")
        except (ApiError, urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last = last or repr(exc)
        log(f"  reintento {attempt}/{MAX_TRIES} tras error ({last}); espero {wait:.0f}s")
        time.sleep(wait)
        wait = min(wait * 2, 600)
        last = ""
    raise ApiError(f"agotados los reintentos: {path} {params}")


def fmt(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def clean(value) -> str:
    if value is None:
        return ""
    return str(value).replace("\r", " ").replace("\n", " ").strip()


def conc_row(item: dict, nif: str, nombre: str) -> list:
    return [
        item.get("id"), clean(item.get("codConcesion")), item.get("idConvocatoria"),
        clean(item.get("numeroConvocatoria")), clean(item.get("fechaConcesion")),
        clean(item.get("fechaAlta")), clean(item.get("beneficiario")), nif, nombre,
        clean(item.get("instrumento")), item.get("importe"), item.get("ayudaEquivalente"),
        clean(item.get("nivel1")), clean(item.get("nivel2")), clean(item.get("nivel3")),
        clean(item.get("codigoInvente")), item.get("idPersona"),
        "1" if item.get("tieneProyecto") else "0",
        clean(item.get("convocatoria")), clean(item.get("descripcionCooficial")),
        clean(item.get("urlBR")),
    ]


# ---------------------------------------------------------------- paginación reanudable

def fetch_window(tag: str, params: dict, stats_extra: dict | None = None) -> dict:
    """Descarga una ventana completa de concesiones; reanuda por offset. Devuelve estadísticas."""
    WORK.mkdir(parents=True, exist_ok=True)
    final = WORK / f"{tag}.csv.gz"
    stat_path = WORK / f"{tag}.json"
    if final.exists() and stat_path.exists():
        return json.loads(stat_path.read_text())
    part = WORK / f"{tag}.part.csv"
    state = WORK / f"{tag}.state.json"
    st = {"offset": 0, "size": PAGE_SIZES[0], "api_total": 0, "kept": 0,
          "masked": 0, "dni": 0, "nie": 0, "other": 0}
    if state.exists() and part.exists():
        st.update(json.loads(state.read_text()))
    else:
        part.write_text("")
    size_idx = PAGE_SIZES.index(st["size"])
    handle = part.open("a", newline="", encoding="utf-8")
    writer = csv.writer(handle, lineterminator="\n")
    while True:
        size = PAGE_SIZES[size_idx]
        if st["offset"] % size:
            size_idx += 1
            continue
        query = dict(params, page=st["offset"] // size, pageSize=size, order="codConcesion", direccion="asc")
        try:
            data = get_json("concesiones/busqueda", query)
        except ApiError as exc:
            if size_idx + 1 < len(PAGE_SIZES):
                size_idx += 1
                log(f"  {tag}: bajo el tamaño de página a {PAGE_SIZES[size_idx]} ({exc})")
                continue
            handle.close()
            raise
        content = data.get("content") or []
        st["api_total"] = data.get("totalElements", st["api_total"])
        for item in content:
            cat, nif, nombre = classify(item.get("beneficiario", ""))
            if cat == "legal":
                writer.writerow(conc_row(item, nif, nombre))
                st["kept"] += 1
            else:
                st[cat] += 1
        handle.flush()
        st["offset"] += len(content)
        st["size"] = size
        state.write_text(json.dumps(st))
        if data.get("last", True) or not content:
            break
        time.sleep(DELAY)
    handle.close()
    # deduplica por id (por si una reanudación repitió una página) y ordena
    rows: dict[str, list] = {}
    with part.open(newline="", encoding="utf-8") as fh:
        for row in csv.reader(fh):
            rows[row[0]] = row
    ordered = sorted(rows.values(), key=lambda r: int(r[0]))
    tmp = WORK / f"{tag}.csv.gz.tmp"
    with gzip.open(tmp, "wt", newline="", encoding="utf-8", compresslevel=9) as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerows(ordered)
    tmp.replace(final)
    result = {"api_total": st["api_total"], "kept": len(ordered), "masked": st["masked"],
              "dni": st["dni"], "nie": st["nie"], "other": st["other"]}
    result.update(stats_extra or {})
    stat_path.write_text(json.dumps(result))
    part.unlink(missing_ok=True)
    state.unlink(missing_ok=True)
    return result


# ---------------------------------------------------------------- manifiesto

def load_manifest() -> dict:
    path = DATA / "manifest.json"
    if path.exists():
        return json.loads(path.read_text())
    return {"concesiones": {}, "convocatorias": {}, "incremental": {}}


def save_manifest(manifest: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    manifest["generado"] = datetime.now().strftime("%Y-%m-%dT%H:%M:%S%z") or ""
    (DATA / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True) + "\n")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_header_file(target: Path, columns: list, sources: list[Path]) -> int:
    """Une ficheros por día ya ordenados (sin cabecera) en uno con cabecera. Devuelve nº de filas."""
    target.parent.mkdir(parents=True, exist_ok=True)
    rows: dict[str, list] = {}
    for src in sources:
        with gzip.open(src, "rt", newline="", encoding="utf-8") as fh:
            for row in csv.reader(fh):
                rows[row[0]] = row
    ordered = sorted(rows.values(), key=lambda r: int(r[0]))
    tmp = target.with_suffix(".tmp")
    with gzip.open(tmp, "wt", newline="", encoding="utf-8", compresslevel=9) as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerow(columns)
        w.writerows(ordered)
    if tmp.stat().st_size > MAX_FILE_BYTES:
        tmp.unlink()
        raise SystemExit(f"{target.name} supera {MAX_FILE_BYTES // 2**20} MB; hay que partirlo")
    tmp.replace(target)
    return len(ordered)


# ---------------------------------------------------------------- comandos

def cmd_concesiones(start: date, end: date) -> int:
    manifest = load_manifest()
    failures: list[str] = []
    year, month = start.year, start.month
    while date(year, month, 1) <= end:
        key = f"{year}-{month:02d}"
        first = max(date(year, month, 1), start)
        last = min(date(year, month, calendar.monthrange(year, month)[1]), end)
        month_complete = last == date(year, month, calendar.monthrange(year, month)[1]) and first == date(year, month, 1)
        target = DATA / "concesiones" / f"{key}.csv.gz"
        if key in manifest["concesiones"] and target.exists():
            log(f"{key}: ya hecho")
        else:
            totals = {"api_total": 0, "kept": 0, "masked": 0, "dni": 0, "nie": 0, "other": 0}
            sources: list[Path] = []
            day = first
            ok = True
            while day <= last:
                tag = day.isoformat()
                try:
                    t0 = time.time()
                    res = fetch_window(tag, {"fechaDesde": fmt(day), "fechaHasta": fmt(day)})
                except ApiError as exc:
                    log(f"FALLO {tag}: {exc}")
                    failures.append(tag)
                    ok = False
                    day += timedelta(days=1)
                    continue
                for k in totals:
                    totals[k] += res.get(k, 0)
                sources.append(WORK / f"{tag}.csv.gz")
                if res.get("api_total"):
                    log(f"{tag}: api={res['api_total']} guardadas={res['kept']} descartadas={res['api_total'] - res['kept']} ({time.time() - t0:.0f}s)")
                day += timedelta(days=1)
            if ok and month_complete:
                n = write_header_file(target, CONC_COLUMNS, sources)
                manifest["concesiones"][key] = dict(totals, filas=n, bytes=target.stat().st_size,
                                                    sha256=sha256(target))
                save_manifest(manifest)
                log(f"{key}: escrito {target.name} ({n} filas, {target.stat().st_size // 1024} KB)")
                for src in sources:
                    src.unlink(missing_ok=True)
                    (WORK / (src.name[:-7] + ".json")).unlink(missing_ok=True)
            elif ok:
                log(f"{key}: rango parcial; los días quedan en {WORK}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    if failures:
        log(f"Terminado con {len(failures)} días fallidos: {failures[:10]}… Vuelve a lanzar para reintentarlos.")
        return 1
    log("Concesiones: terminado sin fallos")
    return 0


def cmd_convocatorias() -> int:
    manifest = load_manifest()
    today = date.today()
    windows = [("pre-2014", date(2000, 1, 1), date(2013, 12, 31))]
    windows += [(str(y), date(y, 1, 1), date(y, 12, 31)) for y in range(2014, today.year + 1)]
    for name, a, b in windows:
        target = DATA / "convocatorias" / f"{name}.csv.gz"
        done = manifest["convocatorias"].get(name)
        if done and target.exists() and b < today:
            log(f"convocatorias {name}: ya hecho")
            continue
        rows: dict[str, list] = {}
        offset = 0
        size = PAGE_SIZES[0]
        while True:
            data = get_json("convocatorias/busqueda", {
                "fechaDesde": fmt(a), "fechaHasta": fmt(min(b, today)), "page": offset // size,
                "pageSize": size, "order": "numeroConvocatoria", "direccion": "asc"})
            content = data.get("content") or []
            for it in content:
                rows[str(it["id"])] = [
                    it.get("id"), clean(it.get("numeroConvocatoria")), clean(it.get("descripcion")),
                    clean(it.get("descripcionLeng")), clean(it.get("fechaRecepcion")),
                    "1" if it.get("mrr") else "0", clean(it.get("nivel1")), clean(it.get("nivel2")),
                    clean(it.get("nivel3")), clean(it.get("codigoInvente"))]
            offset += len(content)
            if data.get("last", True) or not content:
                break
            time.sleep(DELAY)
        ordered = sorted(rows.values(), key=lambda r: int(r[0]))
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        with gzip.open(tmp, "wt", newline="", encoding="utf-8", compresslevel=9) as out:
            w = csv.writer(out, lineterminator="\n")
            w.writerow(CONV_COLUMNS)
            w.writerows(ordered)
        if tmp.stat().st_size > MAX_FILE_BYTES:
            raise SystemExit(f"{target.name} supera el límite")
        tmp.replace(target)
        manifest["convocatorias"][name] = {"filas": len(ordered), "bytes": target.stat().st_size,
                                           "sha256": sha256(target)}
        save_manifest(manifest)
        log(f"convocatorias {name}: {len(ordered)} filas")
        time.sleep(DELAY)
    return 0


def cmd_incremental(start: date, end: date) -> int:
    """Concesiones REGISTRADAS (fechaAlta) entre start y end, sea cual sea su fecha de concesión.

    La API exige acompañar fechaRegInicio/Fin de una ventana fechaDesde/fechaHasta;
    con solo fecha de registro devuelve ERR_MANTENIMIENTO_BBDD por tiempo agotado.
    Una fila por día de registro en data/incremental/YYYY-MM-DD.csv.gz. Quien consuma
    el volcado debe hacer upsert por `id` (el dato puede corregirse a posteriori).
    """
    manifest = load_manifest()
    day = start
    failures = 0
    while day <= end:
        tag = f"reg-{day.isoformat()}"
        try:
            res = fetch_window(tag, {
                "fechaDesde": fmt(FIRST_DATE), "fechaHasta": fmt(end),
                "fechaRegInicio": fmt(day), "fechaRegFin": fmt(day)})
        except ApiError as exc:
            log(f"FALLO {tag}: {exc}")
            failures += 1
            day += timedelta(days=1)
            continue
        target = DATA / "incremental" / f"{day.isoformat()}.csv.gz"
        n = write_header_file(target, CONC_COLUMNS, [WORK / f"{tag}.csv.gz"])
        manifest["incremental"][day.isoformat()] = dict(res, filas=n)
        save_manifest(manifest)
        (WORK / f"{tag}.csv.gz").unlink(missing_ok=True)
        (WORK / f"{tag}.json").unlink(missing_ok=True)
        log(f"{tag}: api={res['api_total']} guardadas={n}")
        day += timedelta(days=1)
    return 1 if failures else 0


def self_test() -> None:
    cases = {
        "B86624442 ECO AL CUADRADO SL": "legal",
        "Q2826004J AGENCIA ESTATAL": "legal",
        "J-30549982-9 FUND.CANARIA NTRA SRA": "other",  # formato no estándar: se descarta (conservador)
        "I20001818 ASSOC.RECREIO DOS ANCIAOS": "legal",
        "***8622** RUBEN VALERO MUÑOZ": "masked",
        "****1234* ANA PEREZ": "masked",
        "12345678Z JUAN PEREZ": "dni",
        "Z3754967S ELISA PIERELLA": "nie",
        "X1234567L PERSONA": "nie",
        "K1234567A MENOR": "other",
        "L1234567A RESIDENTE EXTERIOR": "other",
        "M1234567A EXTRANJERO SIN NIE": "other",
        "GA8904887 VAN LAETHEM LORE": "other",
        "": "other",
    }
    bad = 0
    for text, want in cases.items():
        got = classify(text)[0]
        flag = "ok " if got == want else "MAL"
        bad += got != want
        print(flag, got.ljust(7), text)
    if bad:
        raise SystemExit(1)
    print("self-test ok")


def parse_date(text: str) -> date:
    return datetime.strptime(text, "%Y-%m-%d").date()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=["convocatorias", "concesiones", "incremental"])
    parser.add_argument("--from", dest="start", type=parse_date)
    parser.add_argument("--to", dest="end", type=parse_date)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if args.command is None:
        parser.error("indica un comando")
    end = args.end or date.today()
    if args.command == "convocatorias":
        return cmd_convocatorias()
    if args.command == "concesiones":
        return cmd_concesiones(args.start or FIRST_DATE, end)
    if args.start is None:
        parser.error("incremental necesita --from YYYY-MM-DD")
    return cmd_incremental(args.start, end)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
