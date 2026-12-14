"""Cortes mensuales de pagos (solo ADMIN).

El administrador sube cada mes un Excel con SOLO las casas que están al día (columnas Mz, Villa y Dpto opcional):
las que vienen quedan al día y todas las demás quedan en impago. Cada mes (p. ej. «Nov2026») se puede subir UNA sola vez;
cualquier corrección posterior se hace a mano en Residentes. Queda un historial con el estado de cada casa en cada corte.

Regla de orden: solo el corte más reciente cambia el estado actual de las casas. Si se sube un mes anterior al último ya
cargado, se guarda en el historial pero no modifica el estado de pago.
"""
import difflib
import io
import json
import logging
import re
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from auth import solo_admin
from db import ahora_iso, casas, corte_casas, cortes, engine, fila

log = logging.getLogger("bitacora.cortes")
router = APIRouter()

MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
MAX_BYTES = 5 * 1024 * 1024
MAX_FILAS = 5000
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def nombre_periodo(anio: int, mes: int) -> str:
    return f"{MESES[mes - 1]}{anio}"


def _validar_periodo(anio: int, mes: int) -> None:
    if not 1 <= mes <= 12:
        raise HTTPException(400, "El mes no es válido")
    if not 2024 <= anio <= 2100:
        raise HTTPException(400, "El año no es válido")


# ---------- reconocer casas ----------
_PALABRAS = re.compile(r"\b(mz|manzana|villa|bl|blq|bloque|dpt|dpto|dp|departamento)\b")


def canon(texto: str) -> str:
    """Forma comparable de una casa: sin palabras como Mz/Villa/BL/DPT, sin ceros a la izquierda ni signos.
    «Mz 18 Villa BL.06-07 DPT.2B» y «mz 18, villa 6-7, 2b» dan lo mismo."""
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = _PALABRAS.sub(" ", t)
    trozos = re.findall(r"[a-z0-9]+", t)
    return "|".join(re.sub(r"^0+(?=\d)", "", x) for x in trozos)


def _celda(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _encabezado(c: str) -> str:
    c = unicodedata.normalize("NFKD", c.lower().strip().rstrip("."))
    return "".join(x for x in c if not unicodedata.combining(x))


def desde_facturacion(codigo: str) -> str:
    """Convierte el código del sistema de facturación («MZ01.V01», «MZ18 BL.04-05 DPT.1A») a texto de casa («MZ 01 VILLA 01»…)."""
    c = codigo.upper().strip().rstrip(".")
    c = re.sub(r"^MZ\s*(\d)", r"MZ \1", c)
    return re.sub(r"\.?V(\d)", r" VILLA \1", c)


def _es_local_comercial(codigo: str) -> bool:
    return bool(re.match(r"^\s*LC\b", codigo, re.I))


def leer_excel(contenido: bytes) -> tuple:
    """Devuelve ([(fila, texto de la casa)], [filas omitidas]).
    Acepta la plantilla (columnas Mz, Villa y Dpto, o una sola columna Casa) y el Excel del sistema de facturación
    (columna «codigocliente», con «name» opcional). En el formato de facturación los locales comerciales (LC …) se omiten."""
    try:
        wb = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
        hoja = wb[wb.sheetnames[0]] if "Corte" not in wb.sheetnames else wb["Corte"]
        filas = list(hoja.iter_rows(values_only=True, max_row=MAX_FILAS + 20))
    except Exception:
        raise HTTPException(400, "No se pudo leer el archivo. Debe ser un Excel .xlsx (usa la plantilla).")
    col_mz = col_villa = col_dpto = col_casa = col_cod = col_nombre = None
    inicio = None
    for i, f in enumerate(filas[:15]):
        nombres = [_encabezado(_celda(c)) for c in f]
        for j, n in enumerate(nombres):
            if n in ("mz", "manzana"):
                col_mz = j
            elif n == "villa":
                col_villa = j
            elif n in ("dpto", "dpt", "departamento", "dep"):
                col_dpto = j
            elif n == "casa":
                col_casa = j
            elif n in ("codigocliente", "codigo cliente", "codigo_cliente", "codigo"):
                col_cod = j
            elif n in ("name", "nombre", "cliente"):
                col_nombre = j
        if (col_mz is not None and col_villa is not None) or col_casa is not None or col_cod is not None:
            inicio = i + 1
            break
        col_mz = col_villa = col_dpto = col_casa = col_cod = col_nombre = None
    if inicio is None:
        raise HTTPException(400, "No se encontraron las columnas «Mz» y «Villa» (ni «codigocliente») en el archivo. "
                                 "Descarga la plantilla y úsala.")
    salida = []
    omitidas: List[dict] = []
    nombres_fila: Dict[int, Tuple[str, str]] = {}
    for n, f in enumerate(filas[inicio:], start=inicio + 1):
        def val(j):
            return _celda(f[j]) if j is not None and j < len(f) else ""
        if col_cod is not None and not (col_mz is not None and col_villa is not None):
            codigo = val(col_cod)
            if not codigo:
                continue
            if _es_local_comercial(codigo):
                omitidas.append({"fila": n, "texto": codigo, "motivo": "Local comercial (se omite)"})
                continue
            texto = desde_facturacion(codigo)
        elif col_mz is not None and col_villa is not None:
            mz, villa, dpto = val(col_mz), val(col_villa), val(col_dpto)
            if not (mz or villa or dpto):
                continue
            if mz and villa:
                texto = f"Mz {mz} Villa {villa}" + (f" {dpto}" if dpto else "")
            elif not mz and "mz" in villa.lower():
                texto = villa            # la casa completa escrita en la columna Villa
            else:
                texto = f"Mz {mz} Villa {villa}".strip()  # incompleta: no coincidirá y se lista como no reconocida
        else:
            texto = val(col_casa)
            if not texto:
                continue
        salida.append((n, texto))
        if col_cod is not None and col_nombre is not None:
            nombres_fila[n] = (val(col_nombre), val(col_cod))
    if len(salida) > MAX_FILAS:
        raise HTTPException(400, f"El archivo tiene demasiadas filas (máximo {MAX_FILAS}).")
    return salida, omitidas, nombres_fila


def analizar(conn, anio: int, mes: int, contenido: bytes) -> dict:
    """Compara el Excel con las casas registradas SIN guardar nada (sirve para la vista previa y para aplicar)."""
    periodo = nombre_periodo(anio, mes)
    if conn.execute(select(cortes.c.id).where(cortes.c.periodo == periodo)).first():
        raise HTTPException(409, f"El corte {periodo} ya fue registrado y no se puede volver a subir. "
                                 "Si hay que corregir algo, edita cada casa manualmente en Residentes.")
    filas_excel, omitidas, nombres_fila = leer_excel(contenido)
    todas = [fila(c) for c in conn.execute(select(casas)).all()]
    indice: Dict[str, List[str]] = {}
    for c in todas:
        indice.setdefault(canon(c["casa"]), []).append(c["clave"])
    reconocidas: set = set()
    no_rec: List[dict] = []
    repetidas = 0
    vistas: set = set()
    textos = {c["casa"]: c["casa"].lower() for c in todas}
    for n, texto in filas_excel:
        claves = indice.get(canon(texto)) if canon(texto) else None
        if not claves:
            item = {"fila": n, "texto": nombres_fila.get(n, ("", texto))[1] or texto, "_cmp": texto}
            if n in nombres_fila and nombres_fila[n][0]:
                item["nombre"] = nombres_fila[n][0]
            no_rec.append(item)
            continue
        k = tuple(claves)
        if k in vistas:
            repetidas += 1
        vistas.add(k)
        reconocidas.update(claves)
    for item in no_rec:
        item.setdefault("_cmp", item["texto"])
    for item in no_rec[:50]:
        cerca = difflib.get_close_matches(item["_cmp"].lower(), list(textos.values()), n=1, cutoff=0.6)
        if cerca:
            item["sugerencia"] = next(c for c, t in textos.items() if t == cerca[0])
    for item in no_rec:
        item.pop("_cmp", None)
    previos = {c["clave"]: bool(c["al_dia"]) for c in todas}
    ultimo = conn.execute(select(cortes.c.anio, cortes.c.mes).order_by(cortes.c.anio.desc(), cortes.c.mes.desc()).limit(1)).first()
    modifica = ultimo is None or (anio, mes) > (ultimo.anio, ultimo.mes)
    res = {
        "periodo": periodo, "anio": anio, "mes": mes,
        "filas_archivo": len(filas_excel),
        "casas_registradas": len(todas),
        "quedan_al_dia": len(reconocidas),
        "quedan_impago": len(todas) - len(reconocidas),
        "pasan_a_impago": sum(1 for k, v in previos.items() if v and k not in reconocidas),
        "pasan_a_al_dia": sum(1 for k, v in previos.items() if not v and k in reconocidas),
        "no_reconocidas": no_rec[:200], "total_no_reconocidas": len(no_rec),
        "repetidas": repetidas,
        "omitidas": omitidas[:200], "total_omitidas": len(omitidas),
        "modifica_estado": modifica,
        "ultimo_corte": nombre_periodo(ultimo.anio, ultimo.mes) if ultimo else None,
        "puede_aplicar": bool(reconocidas),
        "motivo_bloqueo": None if reconocidas else "Ninguna casa del archivo coincide con las registradas. Revisa el formato (usa la plantilla).",
    }
    res["_todas"] = todas
    res["_reconocidas"] = reconocidas
    return res


def _publico(res: dict) -> dict:
    return {k: v for k, v in res.items() if not k.startswith("_")}


def _leer_subida(archivo: UploadFile) -> bytes:
    datos = archivo.file.read(MAX_BYTES + 1)
    if not datos:
        raise HTTPException(400, "El archivo está vacío")
    if len(datos) > MAX_BYTES:
        raise HTTPException(400, "El archivo es demasiado grande (máximo 5 MB)")
    return datos


# ---------- respaldo ----------
def respaldar_antes_de_aplicar(periodo: str) -> Optional[str]:
    """Copia consistente de la base (API de respaldo de SQLite) antes de cambiar el estado de pago. En otros motores se omite."""
    if engine.dialect.name != "sqlite" or not engine.url.database:
        return None
    origen = Path(engine.url.database)
    destino_dir = origen.parent / "backups"
    destino_dir.mkdir(exist_ok=True)
    destino = destino_dir / f"bitacora_antes_corte_{periodo}_{datetime.now():%Y%m%d_%H%M%S}.db"
    src = sqlite3.connect(str(origen))
    try:
        dst = sqlite3.connect(str(destino))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return str(destino)


# ---------- rutas ----------
@router.get("/api/cortes")
def listar_cortes(_: dict = Depends(solo_admin)):
    with engine.connect() as conn:
        cs = [fila(c) for c in conn.execute(select(cortes).order_by(cortes.c.anio.desc(), cortes.c.mes.desc())).all()]
    for c in cs:
        c.pop("detalle_no_reconocidas", None)
    return {"cortes": cs, "meses": MESES}


@router.get("/api/cortes/plantilla.xlsx")
def plantilla(con_casas: int = 0, _: dict = Depends(solo_admin)):
    """Plantilla para el cliente. Con con_casas=1 viene con todas las casas registradas (se borran las que NO están al día)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Corte"
    ws.append(["Mz", "Villa", "Dpto"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1E293B")
    if con_casas:
        with engine.connect() as conn:
            lista = [fila(c) for c in conn.execute(select(casas)).all()]
        lista.sort(key=lambda c: c["casa"].lower())
        for c in lista:
            m = re.match(r"^Mz\s+(.+?)\s+Villa\s+(.+)$", c["casa"], re.I)
            ws.append([m.group(1), m.group(2), None] if m else [None, c["casa"], None])
    for fila_ws in ws.iter_rows(min_row=2):
        for celda in fila_ws:
            celda.number_format = "@"
            if isinstance(celda.value, str):
                celda.data_type = "s"
    for col, ancho in zip("ABC", (10, 24, 12)):
        ws.column_dimensions[col].width = ancho
    ws.freeze_panes = "A2"
    ayuda = wb.create_sheet("Instrucciones")
    for linea in [
        "CÓMO LLENAR EL CORTE",
        "1. En la hoja «Corte» escribe SOLO las casas que están AL DÍA. Las que no aparezcan quedarán en impago.",
        "2. Mz = manzana. Villa = número de villa. Dpto = departamento (solo si hay bloques).",
        "3. Ejemplos:   Mz 18 | Villa 03          →  Mz 18 Villa 03",
        "               Mz 18 | Villa 04-05 | 1A  →  Mz 18 Villa BL.04-05 DPT.1A",
        "4. Da igual escribir 3 o 03, mayúsculas o minúsculas.",
        "5. No cambies los títulos de las columnas (Mz, Villa, Dpto).",
        "6. El sistema te mostrará una vista previa antes de aplicar el corte.",
    ]:
        ayuda.append([linea])
    ayuda["A1"].font = Font(bold=True)
    ayuda.column_dimensions["A"].width = 95
    buf = io.BytesIO()
    wb.save(buf)
    nombre = "plantilla_corte_con_casas.xlsx" if con_casas else "plantilla_corte.xlsx"
    return Response(content=buf.getvalue(), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{nombre}"'})


@router.post("/api/cortes/vista-previa")
def vista_previa(anio: int = Form(...), mes: int = Form(...), archivo: UploadFile = File(...),
                 _: dict = Depends(solo_admin)):
    _validar_periodo(anio, mes)
    datos = _leer_subida(archivo)
    with engine.connect() as conn:
        return _publico(analizar(conn, anio, mes, datos))


@router.post("/api/cortes")
def aplicar_corte(anio: int = Form(...), mes: int = Form(...), confirmar: str = Form(""),
                  archivo: UploadFile = File(...), u: dict = Depends(solo_admin)):
    _validar_periodo(anio, mes)
    if confirmar != "1":
        raise HTTPException(400, "Debes confirmar que entiendes que el corte no se podrá volver a subir")
    datos = _leer_subida(archivo)
    with engine.connect() as conn:
        res = analizar(conn, anio, mes, datos)
    if not res["puede_aplicar"]:
        raise HTTPException(400, res["motivo_bloqueo"])
    periodo = res["periodo"]
    try:
        copia = respaldar_antes_de_aplicar(periodo)
    except Exception:
        log.exception("No se pudo respaldar antes del corte %s", periodo)
        raise HTTPException(500, "No se pudo hacer el respaldo previo; el corte NO se aplicó.")
    ahora = ahora_iso()
    reconocidas = res["_reconocidas"]
    detalle = json.dumps(res["no_reconocidas"][:200], ensure_ascii=False)
    try:
        with engine.begin() as conn:
            r = conn.execute(insert(cortes).values(
                periodo=periodo, anio=anio, mes=mes, creado_por=u["usuario"], creado_en=ahora,
                archivo=(archivo.filename or "")[:200], filas_archivo=res["filas_archivo"],
                casas_al_dia=res["quedan_al_dia"], casas_impago=res["quedan_impago"],
                no_reconocidas=res["total_no_reconocidas"], modifico_estado=res["modifica_estado"],
                detalle_no_reconocidas=detalle))
            cid = r.inserted_primary_key[0]
            conn.execute(insert(corte_casas), [
                {"corte_id": cid, "clave": c["clave"], "casa": c["casa"], "al_dia": c["clave"] in reconocidas}
                for c in res["_todas"]])
            if res["modifica_estado"]:
                quien = f"Corte {periodo}"[:50]
                for c in res["_todas"]:
                    nuevo = c["clave"] in reconocidas
                    conn.execute(update(casas).where(casas.c.clave == c["clave"])
                                 .values(al_dia=nuevo, actualizado_por=quien, actualizado_en=ahora))
    except IntegrityError:
        raise HTTPException(409, f"El corte {periodo} ya fue registrado y no se puede volver a subir.")
    log.info("Corte %s aplicado por %s: %s al día, %s impago (respaldo: %s)", periodo, u["usuario"],
             res["quedan_al_dia"], res["quedan_impago"], copia)
    return {**_publico(res), "id": cid, "respaldo": bool(copia)}


@router.get("/api/cortes/{cid}/exportar.xlsx")
def exportar_corte(cid: int, _: dict = Depends(solo_admin)):
    with engine.connect() as conn:
        c = conn.execute(select(cortes).where(cortes.c.id == cid)).first()
        if c is None:
            raise HTTPException(404, "Corte no encontrado")
        filas = [fila(x) for x in conn.execute(select(corte_casas).where(corte_casas.c.corte_id == cid)).all()]
    filas.sort(key=lambda x: x["casa"].lower())
    wb = Workbook()
    ws = wb.active
    ws.title = c.periodo
    ws.append(["Casa", "Estado en el corte"])
    for x in ws[1]:
        x.font = Font(bold=True, color="FFFFFF")
        x.fill = PatternFill("solid", fgColor="1E293B")
    for x in filas:
        ws.append([x["casa"], "Al día" if x["al_dia"] else "Impago"])
        ws[ws.max_row][0].data_type = "s"
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 20
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return Response(content=buf.getvalue(), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="corte_{c.periodo}.xlsx"'})
