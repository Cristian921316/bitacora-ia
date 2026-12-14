"""Cortes mensuales de pagos: subir el Excel de casas al día, vista previa, un corte por mes e historial."""
import io

from openpyxl import Workbook, load_workbook

from conftest import registrar
from cortes import canon


def excel(filas, encabezado=("Mz", "Villa", "Dpto")):
    wb = Workbook()
    ws = wb.active
    ws.title = "Corte"
    ws.append(list(encabezado))
    for f in filas:
        ws.append(list(f))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def previa(admin, filas, anio=2026, mes=11, **k):
    return admin.post("/api/cortes/vista-previa", data={"anio": anio, "mes": mes},
                      files={"archivo": ("corte.xlsx", excel(filas, **k))})


def aplicar(admin, filas, anio=2026, mes=11, confirmar="1"):
    return admin.post("/api/cortes", data={"anio": anio, "mes": mes, "confirmar": confirmar},
                      files={"archivo": ("corte.xlsx", excel(filas))})


def pagos(admin):
    return {r["casa"]: r["al_dia"] for r in admin.get("/api/residentes").json()}


def preparar(admin):
    registrar(admin, "0988391178", "Mz 18 Villa 03", "A")
    registrar(admin, "0977777777", "Mz 18 Villa BL.04-05 DPT.1A", "B")
    registrar(admin, "0966666666", "Mz 2 Villa 5", "C")
    registrar(admin, "0955555555", "Mz 2 Villa 6", "D")


def test_canon_tolera_ceros_palabras_y_formato():
    assert canon("Mz 18 Villa 03") == canon("mz 18, villa 3") == canon("MZ  18 VILLA 03")
    assert canon("Mz 18 Villa BL.04-05 DPT.1A") == canon("Mz 18 Villa 04-05 1A") == canon("Mz 18 Villa 4-5 01a")
    assert canon("Mz 1 Villa 18") != canon("Mz 11 Villa 8")


def test_corte_deja_al_dia_las_que_vienen_y_en_impago_las_demas(admin):
    preparar(admin)
    r = aplicar(admin, [("18", "03", None), ("18", "04-05", "1A"), ("2", "5", None)])
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["periodo"] == "Nov2026" and d["quedan_al_dia"] == 3 and d["quedan_impago"] == 1
    p = pagos(admin)
    assert p["Mz 2 Villa 6"] is False
    assert p["Mz 18 Villa 03"] and p["Mz 18 Villa BL.04-05 DPT.1A"] and p["Mz 2 Villa 5"]
    r = next(x for x in admin.get("/api/residentes").json() if x["casa"] == "Mz 2 Villa 6")
    assert r["pago_actualizado_por"] == "Corte Nov2026"


def test_vista_previa_no_guarda_nada_y_cuenta_los_cambios(admin):
    preparar(admin)
    admin.post("/api/casas/pago", json={"casa": "Mz 2 Villa 6", "al_dia": False})
    d = previa(admin, [("18", "3", None), ("2", "6", None), ("99", "99", None)]).json()
    assert d["quedan_al_dia"] == 2 and d["quedan_impago"] == 2
    assert d["pasan_a_impago"] == 2 and d["pasan_a_al_dia"] == 1
    assert d["total_no_reconocidas"] == 1 and d["no_reconocidas"][0]["texto"] == "Mz 99 Villa 99"
    assert admin.get("/api/cortes").json()["cortes"] == []
    assert pagos(admin)["Mz 2 Villa 5"] is True            # la vista previa no cambió nada


def test_un_mes_no_se_puede_subir_dos_veces(admin):
    preparar(admin)
    assert aplicar(admin, [("18", "03", None)]).status_code == 200
    r = aplicar(admin, [("2", "5", None)])
    assert r.status_code == 409 and "no se puede volver a subir" in r.json()["detail"]
    assert previa(admin, [("2", "5", None)]).status_code == 409
    assert pagos(admin)["Mz 18 Villa 03"] is True and pagos(admin)["Mz 2 Villa 5"] is False   # el 2.º intento no hizo nada
    assert aplicar(admin, [("2", "5", None)], mes=12).status_code == 200                      # otro mes sí


def test_exige_confirmacion(admin):
    preparar(admin)
    assert aplicar(admin, [("18", "03", None)], confirmar="").status_code == 400
    assert admin.get("/api/cortes").json()["cortes"] == []


def test_archivo_sin_coincidencias_no_se_aplica(admin):
    preparar(admin)
    assert previa(admin, [("77", "77", None)]).json()["puede_aplicar"] is False
    assert aplicar(admin, [("77", "77", None)]).status_code == 400
    assert all(pagos(admin).values())          # nadie quedó en impago por un archivo equivocado


def test_mes_anterior_solo_queda_en_el_historial(admin):
    preparar(admin)
    assert aplicar(admin, [("18", "03", None)], mes=11).status_code == 200
    r = aplicar(admin, [("2", "5", None), ("2", "6", None)], mes=10)
    assert r.status_code == 200 and r.json()["modifica_estado"] is False
    assert pagos(admin)["Mz 2 Villa 5"] is False               # el estado sigue siendo el de Nov2026
    assert [c["periodo"] for c in admin.get("/api/cortes").json()["cortes"]] == ["Nov2026", "Oct2026"]


def test_historial_y_exportacion_del_corte(admin):
    preparar(admin)
    aplicar(admin, [("18", "03", None)])
    c = admin.get("/api/cortes").json()["cortes"][0]
    assert c["casas_al_dia"] == 1 and c["casas_impago"] == 3 and c["creado_por"] == "admin"
    x = admin.get(f"/api/cortes/{c['id']}/exportar.xlsx")
    filas = list(load_workbook(io.BytesIO(x.content)).active.iter_rows(values_only=True))
    assert ("Mz 18 Villa 03", "Al día") in filas and ("Mz 2 Villa 5", "Impago") in filas


def test_la_casa_en_impago_por_corte_se_bloquea(admin, wsp):
    preparar(admin)
    aplicar(admin, [("18", "03", None)])
    from conftest import texto
    r = texto(admin, "593966666666", "Hoy viene Juan Pérez")
    assert r.get("bloqueado") is True


def test_plantillas_y_permisos(admin, guardia, anonimo):
    preparar(admin)
    vacia = load_workbook(io.BytesIO(admin.get("/api/cortes/plantilla.xlsx").content))
    assert [c.value for c in vacia["Corte"][1]] == ["Mz", "Villa", "Dpto"] and vacia["Corte"].max_row == 1
    llena = load_workbook(io.BytesIO(admin.get("/api/cortes/plantilla.xlsx?con_casas=1").content))
    assert llena["Corte"].max_row == 5
    assert guardia.get("/api/cortes").status_code == 403
    assert guardia.post("/api/cortes", data={"anio": 2026, "mes": 11, "confirmar": "1"},
                        files={"archivo": ("c.xlsx", excel([]))}).status_code == 403
    assert anonimo.get("/api/cortes").status_code == 401
    assert guardia.get("/cortes", follow_redirects=False).status_code in (302, 303, 307, 403)


def test_la_plantilla_con_casas_se_puede_subir_de_vuelta(admin):
    preparar(admin)
    llena = admin.get("/api/cortes/plantilla.xlsx?con_casas=1").content
    d = admin.post("/api/cortes/vista-previa", data={"anio": 2026, "mes": 11},
                   files={"archivo": ("p.xlsx", llena)}).json()
    assert d["quedan_al_dia"] == 4 and d["total_no_reconocidas"] == 0


def test_archivo_invalido_o_sin_columnas(admin):
    r = admin.post("/api/cortes/vista-previa", data={"anio": 2026, "mes": 11}, files={"archivo": ("x.xlsx", b"no es excel")})
    assert r.status_code == 400
    assert previa(admin, [("1", "2")], encabezado=("A", "B")).status_code == 400
    assert previa(admin, [], anio=2026, mes=13).status_code == 400


def test_excel_del_sistema_de_facturacion(admin):
    """Columnas name + codigocliente: MZ18.V03, bloques con DPT, locales comerciales omitidos y no reconocidas con nombre."""
    preparar(admin)
    filas = [("PEREZ ANA", "MZ18.V03"), ("LOPEZ LUIS", "MZ18 BL.04-05 DPT.1A"), ("CARRION JUAN", "MZ02.V05"),
             ("FARMACIA", "LC FARMACIA 03"), ("SIN CASA", "MZ99.V99."), ("", "")]
    r = previa(admin, filas, encabezado=("name", "codigocliente"))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["quedan_al_dia"] == 3 and d["quedan_impago"] == 1
    assert d["total_omitidas"] == 1 and d["omitidas"][0]["texto"] == "LC FARMACIA 03"
    assert d["total_no_reconocidas"] == 1
    nr = d["no_reconocidas"][0]
    assert nr["texto"] == "MZ99.V99." and nr["nombre"] == "SIN CASA"
    # aplicar: el local comercial no cuenta como no reconocida y las casas quedan bien
    ok = admin.post("/api/cortes", data={"anio": 2026, "mes": 11, "confirmar": "1"},
                    files={"archivo": ("f.xlsx", excel(filas, encabezado=("name", "codigocliente")))})
    assert ok.status_code == 200, ok.text
    p = pagos(admin)
    assert p["Mz 18 Villa 03"] and p["Mz 18 Villa BL.04-05 DPT.1A"] and p["Mz 2 Villa 5"] and not p["Mz 2 Villa 6"]


def test_casa_sin_residentes_desaparece_al_editar_o_borrar(admin):
    """Una casa sin residente no puede existir: al mover o borrar al último residente se limpia la tabla de casas."""
    a = registrar(admin, "0988391178", "Mz 6 Villa 23", "A")
    b = registrar(admin, "0977777777", "Mz 2 Villa 5", "B")
    ids = {r["nombre"]: r["id"] for r in admin.get("/api/residentes").json()}
    assert admin.patch(f"/api/residentes/{ids['A']}", json={"casa": "Mz 06 Villa 23"}).status_code == 200
    assert sorted(pagos(admin)) == ["Mz 06 Villa 23", "Mz 2 Villa 5"]
    from sqlalchemy import select
    from db import casas, engine
    with engine.connect() as c:
        assert sorted(r.casa for r in c.execute(select(casas)).all()) == ["Mz 06 Villa 23", "Mz 2 Villa 5"]
    assert admin.delete(f"/api/residentes/{ids['B']}").status_code == 200
    with engine.connect() as c:
        assert [r.casa for r in c.execute(select(casas)).all()] == ["Mz 06 Villa 23"]
